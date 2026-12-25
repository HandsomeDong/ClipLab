import assert from "node:assert/strict";
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { assertPlatform, isLoginPage, loginCookies, LoginStore } from "../dist-electron/electron/platform-login.js";
import { localBackend, submitDownloads } from "../dist-electron/electron/downloads.js";

const douyin = { domain: ".douyin.com", path: "/", name: "sessionid", value: "test-only" };
const kuaishou = { domain: "www.kuaishou.com", path: "/", name: "kuaishou.server.web_st", value: "fixture" };

function fixture(t) {
  // Use opaque handles, never a developer profile or actual account credentials.
  const dir = mkdtempSync(path.join(tmpdir(), "cliplab-test-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const records = new Map();
  const encryption = {
    isEncryptionAvailable: () => true,
    getSelectedStorageBackend: () => "test",
    encryptString(plain) {
      const id = "sealed-" + records.size;
      records.set(id, plain);
      return Buffer.from(id);
    },
    decryptString: data => records.get(data.toString())
  };
  return { dir, encryption, store: new LoginStore(dir, encryption) };
}

test("only the selected platform's HTTPS pages are allowed in the login view", () => {
  assert.throws(() => assertPlatform("../account"));
  assert(isLoginPage("douyin", "https://www.douyin.com/"));
  assert(isLoginPage("kuaishou", "https://passport.kuaishou.com/auth"));
  for (const url of ["http://douyin.com", "https://douyin.com:1234", "https://douyin.com@example.org",
    "https://www.douyin.com.example.org", "https://notdouyin.com", "https://www.kuaishou.com/",
    "https://example.org/?return=www.douyin.com", "file:///foo", "data:text/html,test", "invalid"]) {
    assert.equal(isLoginPage("douyin", url), false, url);
  }
});

test("visitor IDs, another host, malformed data and expired cookies never establish a login", () => {
  for (const patch of [{ name: "visitor" }, { name: "kuaishou.server.web_st" }, { path: "/other" },
    { domain: "notdouyin.com" }, { domain: "douyin.com", hostOnly: true }, { domain: ".kuaishou.com" },
    { value: "test\r\nheader" }, { value: "x;y" }, { value: "" }, { value: "deleted" }, { expirationDate: 1 }]) {
    assert.equal(loginCookies("douyin", [{ ...douyin, ...patch }]), null);
  }
  assert.equal(loginCookies("kuaishou", [{ ...kuaishou, name: "userId" }]), null);
  assert.equal(loginCookies("kuaishou", [kuaishou, douyin]).length, 1);
  const entries = loginCookies("douyin", [douyin, { ...douyin, name: "other" }, kuaishou]);
  assert.deepEqual(entries.map(c => c.name), ["sessionid", "other"]);
});

test("Kuaishou web and webday7 sessions work for both single-cookie notifications and full checks", () => {
  const visitor = { ...kuaishou, name: "did", value: "anonymous" };
  const account = { ...kuaishou, name: "userId", value: "123" };
  assert.equal(loginCookies("kuaishou", [visitor, account]), null);
  for (const sid of ["web", "webday7"]) {
    for (const suffix of ["st", "ph"]) {
      const auth = { ...kuaishou, name: `kuaishou.server.${sid}_${suffix}`, domain: ".kuaishou.com",
        hostOnly: false, httpOnly: true, secure: true };
      assert.ok(loginCookies("kuaishou", [auth]), auth.name);
      const entries = loginCookies("kuaishou", [visitor, account, auth, douyin]);
      assert.deepEqual(entries?.map(c => c.name), ["did", "userId", auth.name]);
      assert.equal(loginCookies("douyin", [auth]), null);
    }
  }
});

test("Kuaishou does not accept unrelated, expired or empty webday7 markers", () => {
  const auth = { ...kuaishou, name: "kuaishou.server.webday7_st" };
  for (const patch of [
    { name: "kuaishou.server.webday7" }, { name: "kuaishou.server.webday7_st_backup" },
    { name: "kuaishou.server.webday7_id" }, { name: "other.server.webday7_st" },
    { domain: "www.kuaishou.com.example.org" }, { domain: "passport.kuaishou.com" },
    { path: "/passport" }, { value: "0" }, { value: "deleted" }, { value: "" }, { expirationDate: 1 }
  ]) {
    assert.equal(loginCookies("kuaishou", [{ ...kuaishou, name: "userId" }, { ...auth, ...patch }]), null);
  }
});

test("a webday7 login survives restart, expires safely and preserves manual fallback", t => {
  const { store, dir, encryption } = fixture(t);
  t.mock.method(Date, "now", () => 100000);
  const auth = { ...kuaishou, name: "kuaishou.server.webday7_st", expirationDate: 120 };
  const entries = loginCookies("kuaishou", [{ ...kuaishou, name: "did" }, auth]);
  assert.ok(entries);
  store.save("kuaishou", entries);
  const reopened = new LoginStore(dir, encryption);
  assert.equal(reopened.states().kuaishou, "saved");
  assert.equal(reopened.forDownload("kuaishou", "manual"), "did=fixture; kuaishou.server.webday7_st=fixture");
  Date.now.mock.mockImplementation(() => 120000);
  assert.equal(reopened.states().kuaishou, "expired");
  assert.throws(() => reopened.forDownload("kuaishou", "manual"), /重新扫码/);
  reopened.remove("kuaishou");
  assert.equal(reopened.forDownload("kuaishou", "manual"), "manual");
});

test("saved sessions survive restarts, expose only state, and leave manual input intact", t => {
  const { store, dir, encryption } = fixture(t);
  assert.equal(store.forDownload("douyin", " manual "), "manual");
  store.save("douyin", loginCookies("douyin", [douyin]));
  store.save("kuaishou", loginCookies("kuaishou", [kuaishou]));
  const reopened = new LoginStore(dir, encryption);
  assert.deepEqual(reopened.states(), { douyin: "saved", kuaishou: "saved" });
  assert.deepEqual(readdirSync(dir).sort(), ["douyin.bin", "kuaishou.bin"]);
  assert(!readFileSync(path.join(dir, "douyin.bin")).includes(douyin.value));
  assert.equal(reopened.forDownload("douyin", "manual"), "sessionid=test-only");
  assert.throws(() => store.save("douyin", [kuaishou]));
  assert.throws(() => store.remove("../account"));
  store.save("douyin", [{ ...douyin, value: "replacement" }]);
  assert.equal(reopened.forDownload("douyin", ""), "sessionid=replacement");
  reopened.remove("douyin");
  assert.equal(store.forDownload("douyin", "manual"), "manual");
  assert.equal(store.states().kuaishou, "saved");
});

test("encryption failures never overwrite a record or fall back to a different account", t => {
  const { dir, store, encryption } = fixture(t);
  const file = path.join(dir, "douyin.bin");
  encryption.isEncryptionAvailable = () => false;
  assert.throws(() => store.save("douyin", [douyin]));
  assert(!existsSync(file));
  encryption.isEncryptionAvailable = () => true;
  store.save("douyin", [douyin]);
  const before = readFileSync(file);
  encryption.encryptString = () => { throw Error("key unavailable"); };
  assert.throws(() => store.save("douyin", [douyin]));
  assert.deepEqual(readFileSync(file), before);
  writeFileSync(file, "invalid-record");
  assert.equal(store.states().douyin, "unavailable");
  assert.throws(() => store.forDownload("douyin", "manual"));
});

test("expired cookies are pruned and an expired account requires explicit re-login or removal", t => {
  const { store } = fixture(t);
  t.mock.method(Date, "now", () => 100000);
  store.save("douyin", [{ ...douyin, expirationDate: 120 }, { ...douyin, name: "aux", expirationDate: 105 }]);
  Date.now.mock.mockImplementation(() => 110000);
  assert.equal(store.forDownload("douyin", ""), "sessionid=test-only");
  Date.now.mock.mockImplementation(() => 120000);
  assert.equal(store.states().douyin, "expired");
  assert.throws(() => store.forDownload("douyin", "manual"), /重新扫码/);
});

test("desktop batches select only the requested platform and never replay headers on redirects", async t => {
  const { store } = fixture(t);
  store.save("douyin", [douyin]);
  const config = { backendUrl: "http://127.0.0.1:8765", douyinCookie: "manual", kuaishouCookie: "other" };
  let body;
  t.mock.method(globalThis, "fetch", async (endpoint, options) => {
    assert.equal(endpoint.href, config.backendUrl + "/api/tasks/download/batch");
    assert.equal(options.redirect, "error");
    body = JSON.parse(options.body);
    return Response.json({ tasks: [], failed: [] });
  });
  const send = (...shareUrls) => submitDownloads({ shareUrls, outputDirectory: "test" }, config, store);
  await send("分享 https://www.douyin.com/video/1 https://v.kuaishou.com/b/");
  assert.equal(body.douyinCookie, "sessionid=test-only");
  assert.equal(body.kuaishouCookie, "");
  await send("https\\://v.kuaishou.com/a/", "https://www.iesdouyin.com/share/video/1/");
  assert.equal(body.kuaishouCookie, "other");
  assert.equal(body.douyinCookie, "sessionid=test-only");
  await send("https://www.kuaishou.com.example.org/", "https://example.com/?douyin.com", "https://v.douyin.com:8080/");
  assert.equal(body.douyinCookie + body.kuaishouCookie, "");
});

test("credentials stay on loopback and invalid manual values do not reach the network", async t => {
  const { store } = fixture(t);
  const fetch = t.mock.method(globalThis, "fetch", () => { throw Error("unexpected request"); });
  const batch = { shareUrls: ["https://v.douyin.com/a/"], outputDirectory: "test" };
  const submit = (backendUrl, douyinCookie) => submitDownloads(batch, { backendUrl, douyinCookie }, store);
  assert(localBackend(new URL("http://[::1]:8765")));
  for (const url of ["https://example.com", "http://localhost.example.org", "http://192.168.0.1", "http://user@localhost"]) {
    await assert.rejects(submit(url, "manual"), /本机后端/);
  }
  await assert.rejects(submit("http://localhost:8765", "line\nbreak"), /无效字符/);
  store.save("douyin", [douyin]);
  await assert.rejects(submit("http://example.org/", ""), /本机后端/);
  assert.equal(fetch.mock.callCount(), 0);
});
