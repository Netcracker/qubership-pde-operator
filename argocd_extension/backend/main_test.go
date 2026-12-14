package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"
)

func writeRequest(username, groups string) *http.Request {
	req := httptest.NewRequest(http.MethodPost, "/runs", nil)
	if username != "" {
		req.Header.Set(headerArgoUsername, username)
	}
	if groups != "" {
		req.Header.Set(headerArgoGroups, groups)
	}
	return req
}

func TestWriteChecker_AdminAlwaysAllowed(t *testing.T) {
	var hits atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		w.WriteHeader(http.StatusInternalServerError)
	}))
	defer server.Close()
	checker := newWriteChecker(server.URL, "token", time.Minute)
	if !checker.isWriter(writeRequest("admin", "")) {
		t.Fatal("admin should always be allowed to write")
	}
	if checker.isWriter(writeRequest("", "")) {
		t.Fatal("a request without identity should not be allowed to write")
	}
	if hits.Load() != 0 {
		t.Fatalf("operator was contacted %d times, want 0", hits.Load())
	}
}

func TestWriteChecker_QueriesOperatorAndCaches(t *testing.T) {
	var hits atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		if r.Method != http.MethodPost || r.URL.Path != "/api/v1/auth/can-write" {
			t.Errorf("unexpected request %s %s", r.Method, r.URL.Path)
		}
		if got := r.Header.Get("Authorization"); got != "Bearer token" {
			t.Errorf("unexpected Authorization %q", got)
		}
		var body canWriteRequest
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Errorf("decode body: %v", err)
		}
		canWrite := body.Username == "alice"
		for _, group := range body.Groups {
			if group == "pde-writers" {
				canWrite = true
			}
		}
		_ = json.NewEncoder(w).Encode(canWriteResponse{CanWrite: canWrite})
	}))
	defer server.Close()
	checker := newWriteChecker(server.URL, "token", time.Minute)

	if !checker.isWriter(writeRequest("alice", "")) {
		t.Fatal("alice should be a writer")
	}
	if !checker.isWriter(writeRequest("alice", "")) {
		t.Fatal("cached alice should be a writer")
	}
	if hits.Load() != 1 {
		t.Fatalf("operator calls after cache hit = %d, want 1", hits.Load())
	}
	if checker.isWriter(writeRequest("bob", "devs")) {
		t.Fatal("bob should not be a writer")
	}
	if !checker.isWriter(writeRequest("bob", "devs, pde-writers")) {
		t.Fatal("bob in pde-writers should be a writer")
	}
	if hits.Load() != 3 {
		t.Fatalf("operator calls = %d, want 3", hits.Load())
	}
}

func TestWriteChecker_OperatorFailureDeniesWrite(t *testing.T) {
	var hits atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		w.WriteHeader(http.StatusInternalServerError)
	}))
	defer server.Close()
	checker := newWriteChecker(server.URL, "token", time.Minute)
	if checker.isWriter(writeRequest("alice", "")) {
		t.Fatal("operator failure should deny write")
	}
	if checker.isWriter(writeRequest("alice", "")) {
		t.Fatal("operator failure should deny write")
	}
	if hits.Load() != 2 {
		t.Fatalf("operator calls = %d, want 2 (failures must not be cached)", hits.Load())
	}
}

func TestEnvDurationSeconds(t *testing.T) {
	const name = "PDE_RBAC_CACHE_TTL_SECONDS"
	if got := envDurationSeconds(name, rbacCacheTTLDefault); got != rbacCacheTTLDefault {
		t.Fatalf("unset = %v, want %v", got, rbacCacheTTLDefault)
	}
	t.Setenv(name, "120")
	if got := envDurationSeconds(name, rbacCacheTTLDefault); got != 2*time.Minute {
		t.Fatalf("120 = %v, want 2m", got)
	}
	for _, raw := range []string{"not-a-number", "0", "-5"} {
		t.Setenv(name, raw)
		if got := envDurationSeconds(name, rbacCacheTTLDefault); got != rbacCacheTTLDefault {
			t.Fatalf("%q = %v, want fallback %v", raw, got, rbacCacheTTLDefault)
		}
	}
}
