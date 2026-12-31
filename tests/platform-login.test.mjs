import assert from "node:assert/strict";
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { firstShareLink, sites } from "../dist-electron/src/shared/platforms.js";
import { assertPlatform, isLoginPage, loginCookies, LoginStore } from "../dist-electron/electron/platform-login.js";
import { localBackend, submitDownloads } from "../dist-electron/electron/downloads.js";
import { pairingTarget, syncLogin } from "../dist-electron/electron/account-sync.js";
import { copyCookies } from "../dist-electron/electron/cookie-clipboard.js";
import { encodeCookies, parseCookies, validCookieHeader } from "../dist-electron/src/shared/cookie-transfer.js";
import { createServer } from "node:http";
import { randomBytes } from "node:crypto";

test("account pairing requires a literal local destination and the selected platform", async () => {
  for (const target of ["http://example.org", "https://1.1.1.1", "http://127.0.0.1@evil.test",
    "http://127.0.0.1/redirect", "http://192.168.0.1/?address=1", "file:///foo", "http://0177.0.0.1"]) {
    assert.throws(() => pairingTarget(target));
  }
  assert.equal(pairingTarget("http://192.168.1.50:9999/"), "http://192.168.1.50:9999");
  const origin = "http://127.0.0.1:9999";
  const code = "CL1.douyin." + randomBytes(16).toString("hex") + "." + randomBytes(32).toString("base64url");
  const store = { forDownload() { assert.fail("login must not be opened before consent"); } };
  await assert.rejects(syncLogin("tiktok", origin, code, store, async () => true), /配对码/);
  assert.equal(await syncLogin("douyin", origin, code, store, async site => {
    assert.equal(site, origin); return false;
  }), false);
});

test("only the selected login is sealed and neither redirects nor fake receipts authorize a sync", async t => {
  const code = "CL1.douyin." + randomBytes(16).toString("hex") + "." + randomBytes(32).toString("base64url");
  const secret = "sessionid=local-fixture";
  const store = { forDownload(platform, manual) {
    assert.equal(platform, "douyin"); assert.equal(manual, ""); return secret;
  } };
  let sent = 0;
  const server = createServer(async (req, res) => {
    assert.equal(req.url, "/api/pair/import");
    let body = "";
    for await (const data of req) body += data;
    assert.equal(body.includes(secret), false);
    assert.equal(body.includes(code.split(".").at(-1)), false);
    assert.deepEqual(Object.keys(JSON.parse(body)).sort(), ["payload", "ticket"]);
    if (!sent++) res.writeHead(307, { Location: "/unexpected" });
    res.end(JSON.stringify({ receipt: "not-authenticated" }));
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  t.after(() => server.close());
  for (let n = 0; n < 2; n++) {
    await assert.rejects(syncLogin("douyin", "http://127.0.0.1:" + server.address().port, code, store, async () => true), /未收到/);
  }
  assert.equal(sent, 2);
});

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

test("one explicit copy uses the active ClipLab account and returns only platform IDs", t => {
  const { store } = fixture(t);
  store.save("douyin", loginCookies("douyin", [douyin]));
  const config = { douyinCookie: "unused=manual", bilibiliCookie: "  SESSDATA=foo%2B; demo=x==  " };
  const clipboard = [];
  const write = value => clipboard.push(value);
  const result = copyCookies("douyin", config, store, write);
  assert.deepEqual(result, { copied: ["douyin"], skipped: [] });
  assert.deepEqual(clipboard, ["sessionid=test-only"]);
  copyCookies("bilibili", config, store, write);
  assert.equal(clipboard[1], "SESSDATA=foo%2B; demo=x==");
  assert.throws(() => copyCookies("../all", config, store, write), /不支持/);
  assert.throws(() => copyCookies(undefined, config, store, write), /不支持/);
  assert.equal(clipboard.length, 2);
});

test("copy all round trips a single line, skips unreadable and empty accounts and never falls back", t => {
  const { store, dir } = fixture(t);
  store.save("douyin", loginCookies("douyin", [douyin]));
  writeFileSync(path.join(dir, "kuaishou.bin"), "unreadable");
  const config = { douyinCookie: "old=hidden", kuaishouCookie: "old=inactive",
    xiaohongshuCookie: "web_session=test; a=b=c", tiktokCookie: "bad=a\nother=invalid" };
  let text;
  assert.deepEqual(copyCookies("all", config, store, value => text = value),
    { copied: ["douyin", "xiaohongshu"], skipped: ["kuaishou", "tiktok"] });
  assert.doesNotMatch(text, /[\r\n]|hidden|inactive|invalid/);
  assert.deepEqual(parseCookies(text), [["douyin", "sessionid=test-only"], ["xiaohongshu", "web_session=test; a=b=c"]]);
  store.remove("douyin");
  copyCookies("all", { bilibiliCookie: "SESSDATA=only" }, store, value => text = value);
  assert.deepEqual(parseCookies(text), [["bilibili", "SESSDATA=only"]]);
  copyCookies("all", {}, store, () => assert.fail("must leave clipboard unchanged"));
});

test("bulk import rejects invalid, oversized and ambiguous input before submitting any platform", () => {
  const example = ["douyin", "sessionid=fixture"];
  for (const cookies of [[], [example, example], [example, ["other", "a=b"]], [["__proto__", "x=y"]],
    [["tiktok", ""]], [["bilibili", "a=b\rc=d"]], [["kuaishou", "a=" + "a".repeat(32767)]],
    [["tiktok", "bad cookie"]], [["douyin", "sessionid=ok", "extra"]], [null]]) {
    assert.equal(parseCookies(encodeCookies(cookies)), null);
  }
  for (const text of ["", "bad JSON", "sessionid=plain", "[]", "null", "{}", '{"format":"future","cookies":[]}']) {
    assert.equal(parseCookies(text), null);
  }
  const all = Object.keys(sites).map(id => [id, "key=" + "abc%2B=" + "x".repeat(32757)]);
  assert.deepEqual(parseCookies(encodeCookies(all)), all);
  assert.equal(validCookieHeader(encodeCookies([example])), false);
});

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
  assert.deepEqual(reopened.states(), { douyin: "saved", kuaishou: "saved", xiaohongshu: "manual", bilibili: "manual", tiktok: "manual" });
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

test("share links, official login sites and short links are handled separately", () => {
  for (const id of Object.keys(sites)) {
    assertPlatform(id);
    assert.ok(isLoginPage(id, sites[id].url));
  }
  for (const id of ["toString", "__proto__", "constructor", "../tiktok", "xhs", null]) {
    assert.throws(() => assertPlatform(id));
  }
  assert.equal(firstShareLink("笔记 https\\://xhslink.com/o/abc。")?.platform, "xiaohongshu");
  assert.equal(firstShareLink("https://m.bilibili.com/video/BVabc?p=2")?.platform, "bilibili");
  assert.equal(firstShareLink("https://vt.tiktok.com/example/")?.platform, "tiktok");
  assert.equal(firstShareLink("https://b23.tv/demo https://xhslink.com/demo")?.platform, "bilibili");
  for (const url of ["https://www.tiktok.com.evil.invalid/", "https://user@b23.tv/",
    "https://xhslink.com:8080/o/demo", "https://invalid.example/?next=https://www.bilibili.com/"]) {
    assert.equal(firstShareLink(url), null);
  }
  assert.equal(isLoginPage("xiaohongshu", "https://xhslink.com/"), false);
  assert.equal(isLoginPage("bilibili", "https://b23.tv/"), false);
  assert.equal(isLoginPage("tiktok", "https://douyin.com/"), false);
});

test("new login profiles reject visitor IDs, expired entries and lookalike domains", t => {
  const { store } = fixture(t);
  for (const [platform, name, visitor] of [
    ["xiaohongshu", "web_session", "a1"],
    ["bilibili", "SESSDATA", "DedeUserID"],
    ["tiktok", "sessionid", "ttwid"]
  ]) {
    const account = { domain: "." + sites[platform].domain, path: "/", name, value: "fake-" + platform };
    for (const patch of [{ name: visitor }, { value: "deleted" }, { expirationDate: 1 },
      { path: "/login" }, { domain: account.domain + ".invalid" }, { hostOnly: true }]) {
      assert.equal(loginCookies(platform, [{ ...account, ...patch }]), null);
    }
    const entries = loginCookies(platform, [account, douyin, kuaishou]);
    assert.deepEqual(entries?.map(entry => entry.name), [name]);
    store.save(platform, entries);
    assert.equal(store.states()[platform], "saved");
    assert.equal(store.forDownload(platform, "manual"), name + "=fake-" + platform);
    store.remove(platform);
    assert.equal(store.forDownload(platform, "manual"), "manual");
  }
  assert.equal(loginCookies("douyin", [{...douyin, domain: ".tiktok.com"}]), null);
  assert.equal(loginCookies("tiktok", [douyin]), null);
  assert.equal(loginCookies("bilibili", [{...douyin, domain: "passport.bilibili.com", name: "SESSDATA"}]), null);
});

test("new platforms use only their own login and refuse external backends", async t => {
  const { store } = fixture(t);
  const config = {
    backendUrl: "http://localhost:8765", douyinCookie: "test=d", kuaishouCookie: "test=k",
    bilibiliCookie: "test=b", xiaohongshuCookie: "test=x", tiktokCookie: "test=t"
  };
  const submitted = [];
  t.mock.method(globalThis, "fetch", async (_endpoint, options) => {
    submitted.push(JSON.parse(options.body));
    return Response.json({ tasks: [], failed: [] });
  });
  const send = (shareUrls, endpoint = config.backendUrl) =>
    submitDownloads({ shareUrls, outputDirectory: "sample" }, { ...config, backendUrl: endpoint }, store);
  await send(["https://xhslink.com/o/sample", "https://b23.tv/example"]);
  const first = submitted[0];
  assert.equal(first.xiaohongshuCookie, "test=x");
  assert.equal(first.bilibiliCookie, "test=b");
  assert.equal(first.tiktokCookie + first.kuaishouCookie + first.douyinCookie, "");
  await send(["https://vm.tiktok.com/example/ https://b23.tv/example"]);
  assert.equal(submitted[1].tiktokCookie, "test=t");
  assert.equal(submitted[1].bilibiliCookie, "");
  await assert.rejects(send(["https://www.xiaohongshu.com/explore/demo"], "https://remote.invalid"), /本机/);
  assert.equal(submitted.length, 2);
});
