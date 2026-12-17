package main

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"log"
	"net/http"
	"os"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	operatorAPIPrefix  = "/api/v1"
	headerArgoUsername = "Argocd-Username"
	headerArgoGroups   = "Argocd-User-Groups"
	localAdminUsername = "admin"
	rbacCacheTTLDefault = 5 * time.Minute
	rbacCheckTimeout    = 5 * time.Second
)

type writeChecker struct {
	operatorBase  string
	operatorToken string
	client        *http.Client
	cacheTTL      time.Duration
	mu            sync.Mutex
	cache         map[string]writeCacheEntry
}

type writeCacheEntry struct {
	canWrite bool
	expires  time.Time
}

type canWriteRequest struct {
	Username string   `json:"username"`
	Groups   []string `json:"groups"`
}

type canWriteResponse struct {
	CanWrite bool `json:"canWrite"`
}

func main() {
	operatorBase := strings.TrimRight(envOrDefault("PDE_OPERATOR_BASE_URL", "http://pde-operator.pde-system.svc:8000"), "/")
	operatorToken := strings.TrimSpace(os.Getenv("PDE_OPERATOR_API_TOKEN"))
	listenAddr := envOrDefault("LISTEN_ADDR", ":8081")
	rbac := newWriteChecker(
		operatorBase,
		operatorToken,
		envDurationSeconds("PDE_RBAC_CACHE_TTL_SECONDS", rbacCacheTTLDefault),
	)

	client := &http.Client{Timeout: 60 * time.Second}

	mux := http.NewServeMux()

	mux.HandleFunc("/healthz", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte(`{"status":"ok"}`))
	})

	mux.HandleFunc("/capabilities", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet && r.Method != http.MethodHead {
			http.Error(w, `{"detail":"method_not_allowed"}`, http.StatusMethodNotAllowed)
			return
		}
		username := argoUsername(r)
		payload, _ := json.Marshal(map[string]any{
			"canWrite": rbac.isWriter(r),
			"username": username,
		})
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusOK)
		if r.Method != http.MethodHead {
			_, _ = w.Write(payload)
		}
	})

	// Pass-through: /<path>?q=... -> <operator>/api/v1/<path>?q=...
	// Argo proxy strips /extensions/<name> before forwarding.
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		if !isSafeMethod(r.Method) && !rbac.isWriter(r) {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(http.StatusForbidden)
			_, _ = w.Write([]byte(`{"detail":"write_forbidden"}`))
			return
		}

		path := r.URL.Path
		if path == "" {
			path = "/"
		}
		targetURL := operatorAPIURL(operatorBase, path, r.URL.RawQuery)

		req, err := http.NewRequestWithContext(r.Context(), r.Method, targetURL, r.Body)
		if err != nil {
			http.Error(w, `{"detail":"failed to build request"}`, http.StatusInternalServerError)
			return
		}
		req.Header = r.Header.Clone()
		req.Header.Del("Cookie")
		req.Header.Del("Authorization")
		setBearer(req, operatorToken)

		resp, err := client.Do(req)
		if err != nil {
			http.Error(w, `{"detail":"operator_unreachable"}`, http.StatusBadGateway)
			return
		}
		defer func() { _ = resp.Body.Close() }()
		copyResponse(w, resp)
	})

	log.Printf("pde-argo-extension backend listening on %s operator=%s", listenAddr, operatorBase)
	log.Fatal(http.ListenAndServe(listenAddr, mux))
}

func newWriteChecker(operatorBase, operatorToken string, cacheTTL time.Duration) *writeChecker {
	return &writeChecker{
		operatorBase:  operatorBase,
		operatorToken: operatorToken,
		client:        &http.Client{Timeout: rbacCheckTimeout},
		cacheTTL:      cacheTTL,
		cache:         make(map[string]writeCacheEntry),
	}
}

func (c *writeChecker) isWriter(r *http.Request) bool {
	username := argoUsername(r)
	if username == localAdminUsername {
		return true
	}
	groups := parseGroups(r.Header.Get(headerArgoGroups))
	if username == "" && len(groups) == 0 {
		return false
	}
	key := username + "\x00" + strings.Join(groups, "\x00")
	now := time.Now()
	c.mu.Lock()
	entry, ok := c.cache[key]
	c.mu.Unlock()
	if ok && now.Before(entry.expires) {
		return entry.canWrite
	}
	canWrite, ok := c.query(r.Context(), username, groups)
	if ok {
		storedAt := time.Now()
		c.mu.Lock()
		for cachedKey, cached := range c.cache {
			if !storedAt.Before(cached.expires) {
				delete(c.cache, cachedKey)
			}
		}
		c.cache[key] = writeCacheEntry{canWrite: canWrite, expires: storedAt.Add(c.cacheTTL)}
		c.mu.Unlock()
	}
	return canWrite
}

func (c *writeChecker) query(ctx context.Context, username string, groups []string) (bool, bool) {
	body, err := json.Marshal(canWriteRequest{Username: username, Groups: groups})
	if err != nil {
		return false, false
	}
	target := operatorAPIURL(c.operatorBase, "/auth/can-write", "")
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, target, bytes.NewReader(body))
	if err != nil {
		return false, false
	}
	req.Header.Set("Content-Type", "application/json")
	setBearer(req, c.operatorToken)
	resp, err := c.client.Do(req)
	if err != nil {
		return false, false
	}
	defer func() { _ = resp.Body.Close() }()
	if resp.StatusCode != http.StatusOK {
		return false, false
	}
	var result canWriteResponse
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return false, false
	}
	return result.CanWrite, true
}

func parseGroups(raw string) []string {
	groups := make([]string, 0)
	for _, part := range strings.Split(raw, ",") {
		part = strings.TrimSpace(part)
		if part != "" {
			groups = append(groups, part)
		}
	}
	slices.Sort(groups)
	return groups
}

func argoUsername(r *http.Request) string {
	return strings.TrimSpace(r.Header.Get(headerArgoUsername))
}

func operatorAPIURL(base, path, rawQuery string) string {
	url := base + operatorAPIPrefix + path
	if rawQuery != "" {
		url += "?" + rawQuery
	}
	return url
}

func setBearer(req *http.Request, token string) {
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
}

func isSafeMethod(method string) bool {
	switch method {
	case http.MethodGet, http.MethodHead, http.MethodOptions:
		return true
	default:
		return false
	}
}

func envOrDefault(name string, fallback string) string {
	if value := strings.TrimSpace(os.Getenv(name)); value != "" {
		return value
	}
	return fallback
}

func envDurationSeconds(name string, fallback time.Duration) time.Duration {
	raw := envOrDefault(name, "")
	if raw == "" {
		return fallback
	}
	seconds, err := strconv.Atoi(raw)
	if err != nil || seconds <= 0 {
		log.Printf(
			"ignoring invalid %s=%q: expected a positive integer number of seconds; using %v",
			name,
			raw,
			fallback,
		)
		return fallback
	}
	return time.Duration(seconds) * time.Second
}

func copyResponse(w http.ResponseWriter, resp *http.Response) {
	for key, values := range resp.Header {
		for _, value := range values {
			w.Header().Add(key, value)
		}
	}
	w.WriteHeader(resp.StatusCode)
	_, _ = io.Copy(w, resp.Body)
}
