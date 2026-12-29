"""可测的性能对比：2.0.32 基线页面 vs 当前页面（同一台机器、同一个无头 Chrome）。

测的是 JS 热点路径（不是相机预览/原生解码）：
  liveBurstMs        2000 次原生实时回传 + 1 次渲染（模拟一帧内的回传）
  meterSyncMs        20000 次 meterSyncRect(false) 稳态（取景框位置不变）
  meterSyncGeb       meterSyncRect 里 getElementById 的调用次数
  meterSyncGbcr      meterSyncRect 里 getBoundingClientRect 的调用次数
  renderSameMs       2000 次内容不变的 render()
  renderSameMutations 200 次内容不变的 render() 触发的 DOM 变更数
用法：python selftest/perf_bench.py
基线：selftest/baseline/index-2.0.32.html（升级前的页面副本，仅作对比，不进 APK）
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.dirname(HERE)
CURRENT = os.path.join(BUILD, "..", "www", "index.html")
BASELINE = os.path.join(HERE, "baseline", "index-2.0.32.html")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
RESULT = os.path.join(HERE, "perf.txt")

HEAD = r"""
<script>
window.__errors = [];
window.onerror = function (m) { window.__errors.push(String(m)); };
window.__calls = [];
(function () {
  var oGeb = document.getElementById.bind(document);
  document.getElementById = function (id) {
    if (window.__count) window.__count.geb++;
    return oGeb(id);
  };
  var oGbcr = Element.prototype.getBoundingClientRect;
  Element.prototype.getBoundingClientRect = function () {
    if (window.__count) window.__count.gbcr++;
    return oGbcr.call(this);
  };
})();
(function () {
  var names = ['showMeter', 'updateMeterRect', 'setMeterVisible', 'setMeterRotation',
               'setMeterMirror', 'setMeterFov', 'hideMeter'];
  var impl = {};
  names.forEach(function (n) {
    impl[n] = function () {
      window.__calls.push({ m: n, a: [].slice.call(arguments) });
      if (n === 'showMeter') return true;
    };
  });
  window.Mini99Native = new Proxy(impl, {
    get: function (t, p) {
      if (p in t) return t[p];
      return function () { window.__calls.push({ m: String(p), unknown: true }); };
    }
  });
})();
try {
  if (!navigator.mediaDevices) {
    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: function () { return Promise.reject(new Error('fake')); } },
      configurable: true
    });
  } else {
    navigator.mediaDevices.getUserMedia = function () { return Promise.reject(new Error('fake')); };
  }
} catch (e) {}
</script>
"""

BODY = r"""
<pre id="bench"></pre>
<script>
(function () {
  var out = {};
  try {
    var ds = document.getElementById('distSwitch');
    ds.checked = true; ds.dispatchEvent(new Event('change'));
    var as = document.getElementById('autoSwitch');
    as.checked = true; as.dispatchEvent(new Event('change'));
    for (var w = 0; w < 50; w++) { window.Mini99_onMeterLive(1.2 + (w % 5) * 0.1, 12 + (w % 7) * 0.1); }
    window.render();

    // 1) 一帧内的实时回传：2000 次回调 + 1 次渲染
    var t0 = performance.now();
    for (var i = 0; i < 2000; i++) {
      window.Mini99_onMeterLive(1.2 + (i % 5) * 0.1, 12 + (i % 7) * 0.1);
    }
    window.render();
    out.liveBurstMs = performance.now() - t0;

    // 2) 帧循环稳态：取景框位置不变时 20000 次同步
    window.__count = { geb: 0, gbcr: 0 };
    t0 = performance.now();
    for (var j = 0; j < 20000; j++) { window.meterSyncRect(false); }
    out.meterSyncMs = performance.now() - t0;
    out.meterSyncGeb = window.__count.geb;
    out.meterSyncGbcr = window.__count.gbcr;
    window.__count = null;

    // 3) 内容不变的重复渲染：2000 次
    t0 = performance.now();
    for (var k = 0; k < 2000; k++) { window.render(); }
    out.renderSameMs = performance.now() - t0;

    // 4) 内容不变时 DOM 变更数（200 次 render）
    var muts = 0;
    var mo = new MutationObserver(function (recs) { muts += recs.length; });
    mo.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true });
    for (var q = 0; q < 200; q++) { window.render(); }
    muts += mo.takeRecords().length;
    mo.disconnect();
    out.renderSameMutations = muts;
    out.errors = (window.__errors || []).length;
  } catch (e) {
    out.error = String((e && e.stack) || e);
  }
  document.getElementById('bench').textContent = JSON.stringify(out);
})();
</script>
"""

KEYS = [
    ("liveBurstMs", "2000 次实时回传+1次渲染 (ms)"),
    ("meterSyncMs", "20000 次 meterSyncRect 稳态 (ms)"),
    ("meterSyncGeb", "meterSyncRect 内 getElementById 次数"),
    ("meterSyncGbcr", "meterSyncRect 内 getBoundingClientRect 次数"),
    ("renderSameMs", "2000 次内容不变 render (ms)"),
    ("renderSameMutations", "200 次内容不变 render 的 DOM 变更数"),
]


def build(src_path, tag):
    page = open(src_path, encoding="utf-8").read()
    page = page.replace("</head>", HEAD + "</head>", 1)
    page = page.replace("</body>", BODY + "</body>", 1)
    out = os.path.join(HERE, "_perf-%s.html" % tag)
    open(out, "w", encoding="utf-8", newline="\n").write(page)
    return out


def run_once(html_path):
    profile = os.path.join(tempfile.gettempdir(), "dsh-chrome-perf")
    shutil.rmtree(profile, ignore_errors=True)
    url = "file:///" + html_path.replace("\\", "/")
    cmd = [
        CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--disable-breakpad",
        "--no-first-run", "--user-data-dir=" + profile, "--window-size=430,932",
        "--dump-dom", url,
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=180)
    shutil.rmtree(profile, ignore_errors=True)
    dump = proc.stdout.decode("utf-8", "replace")
    m = re.search(r'<pre id="bench">(.*?)</pre>', dump, re.S)
    if not m:
        raise RuntimeError("no bench block (chrome exit %s)" % proc.returncode)
    text = m.group(1).replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    data = json.loads(text)
    if data.get("error"):
        raise RuntimeError(data["error"])
    return data


def main():
    if not os.path.isfile(BASELINE):
        raise SystemExit("缺少基线页面: " + BASELINE)
    base_html = build(BASELINE, "base")
    cur_html = build(CURRENT, "cur")
    reps = 5
    base_runs = [run_once(base_html) for _ in range(reps)]
    cur_runs = [run_once(cur_html) for _ in range(reps)]
    lines = []
    lines.append("格式：指标 | 2.0.32 基线 (5 次取最小) | 当前 (5 次取最小) | 变化")
    summary = {}
    for key, label in KEYS:
        b = min(r[key] for r in base_runs)
        c = min(r[key] for r in cur_runs)
        if key in ("meterSyncGeb", "meterSyncGbcr", "renderSameMutations"):
            change = ("-%d" % (b - c)) if b >= c else ("+%d" % (c - b))
        else:
            ratio = (b / c) if c > 0 else 0
            change = ("%.1fx 更快" % ratio) if ratio >= 1 else ("%.2fx 更慢" % (1 / ratio if ratio else 0))
        summary[key] = (b, c)
        lines.append("%s (%s) | %s | %s | %s" % (label, key, round(b, 3), round(c, 3), change))
    text = "\n".join(lines)
    open(RESULT, "w", encoding="utf-8").write(text + "\n")
    print(text)
    print("result:", RESULT)


if __name__ == "__main__":
    main()
