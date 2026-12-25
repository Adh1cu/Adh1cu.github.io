// 节点测速日志：定时测延迟，写 Loon 脚本日志 + persistentStore 历史
// 参数（插件 [Argument]）：
//   groups    留空 = 测每个策略组当前选中的节点；填组名（逗号分隔）= 测这些组里的全部节点
//   maxNodes  最多测多少个，默认 40，防节点太多耗电
//   notifyFail 有节点测不通时发通知，默认关（只记日志）
//   testUrl   测速地址，默认 generate_204
var args = (typeof $argument === "object" && $argument) ? $argument : {};
var groupsArg = String(args.groups || "").trim();
var maxNodes = parseInt(args.maxNodes, 10) || 40;
var notifyFail = args.notifyFail === true || args.notifyFail === "true";
var testUrl = String(args.testUrl || "https://www.gstatic.com/generate_204");
var TIMEOUT_MS = 5000;
var CONCURRENCY = 4;
var STORE_KEY = "loon-node-speed-history";

function nowStr() {
  var d = new Date();
  function p(n) { return (n < 10 ? "0" : "") + n; }
  return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) +
    " " + p(d.getHours()) + ":" + p(d.getMinutes());
}

function collectTargets(cb) {
  var config = {};
  try { config = JSON.parse($config.getConfig() || "{}"); } catch (e) {}
  var allGroups = config.all_policy_groups || [];

  if (!groupsArg) {
    // 每个策略组测当前选中（node 参数传组名即走该组当前选择）
    var targets = allGroups.map(function (g) {
      var sel = "";
      try { sel = $config.getSelectedPolicy(g) || ""; } catch (e) {}
      return { label: g + (sel ? " → " + sel : ""), node: g };
    });
    cb(targets.slice(0, maxNodes));
    return;
  }

  var wanted = groupsArg.split(/[,，]/).map(function (s) { return s.trim(); }).filter(Boolean);
  var targets = [];
  var seen = {};
  var i = 0;
  (function nextGroup() {
    if (i >= wanted.length) { cb(targets.slice(0, maxNodes)); return; }
    var g = wanted[i++];
    $config.getSubPolicies(g, function (text) {
      var subs = [];
      try { subs = text ? JSON.parse(text) : []; } catch (e) {}
      if (!subs.length) console.log("[测速] 组不存在或为空: " + g);
      subs.forEach(function (name) {
        if (/^(DIRECT|REJECT)/i.test(name) || seen[name]) return;
        seen[name] = true;
        targets.push({ label: name, node: name });
      });
      nextGroup();
    });
  })();
}

function testOne(target, done) {
  var start = Date.now();
  var finished = false;
  function finish(ok, info) {
    if (finished) return;
    finished = true;
    done({ label: target.label, ok: ok, ms: ok ? Date.now() - start : null, info: info });
  }
  try {
    $httpClient.get({
      url: testUrl,
      timeout: TIMEOUT_MS,
      node: target.node,
      "auto-redirect": false
    }, function (error, response) {
      if (error) finish(false, String(error));
      else finish(true, "HTTP " + (response && response.status));
    });
  } catch (e) {
    finish(false, String(e && e.message || e));
  }
  setTimeout(function () { finish(false, "timeout"); }, TIMEOUT_MS + 1000);
}

collectTargets(function (targets) {
  if (!targets.length) {
    console.log("[测速] 没有可测目标，检查 groups 参数");
    $done();
    return;
  }
  var results = [];
  var idx = 0, running = 0;
  function pump() {
    while (running < CONCURRENCY && idx < targets.length) {
      running++;
      testOne(targets[idx++], function (r) {
        running--;
        results.push(r);
        console.log("[测速] " + r.label + " " + (r.ok ? r.ms + "ms" : "失败(" + r.info + ")"));
        if (results.length === targets.length) finishAll();
        else pump();
      });
    }
  }
  function finishAll() {
    var ok = results.filter(function (r) { return r.ok; })
      .sort(function (a, b) { return a.ms - b.ms; });
    var bad = results.filter(function (r) { return !r.ok; });
    var line = nowStr() + " 共" + results.length + " 成功" + ok.length + " 失败" + bad.length +
      (ok.length ? " 最快 " + ok[0].label + " " + ok[0].ms + "ms" : "") +
      (bad.length ? " 不通: " + bad.map(function (r) { return r.label; }).join("、") : "");
    console.log("[测速汇总] " + line);

    // 历史存最近 20 次汇总，日志里也能翻
    try {
      var hist = [];
      try { hist = JSON.parse($persistentStore.read(STORE_KEY) || "[]"); } catch (e) {}
      hist.push({ t: nowStr(), total: results.length, ok: ok.length,
        fastest: ok.length ? ok[0].label + " " + ok[0].ms + "ms" : null,
        failed: bad.map(function (r) { return r.label; }) });
      if (hist.length > 20) hist = hist.slice(hist.length - 20);
      $persistentStore.write(JSON.stringify(hist), STORE_KEY);
    } catch (e) {}

    if (notifyFail && bad.length) {
      $notification.post("节点测速", bad.length + " 个不通", line);
    }
    $done();
  }
  pump();
});
