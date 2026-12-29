"""页面回归自测：假 Mini99Native 桥 / 假 mediaDevices + 本机 Chrome 无头跑断言。

用法：python selftest/run_selftest.py
场景：
  fresh    首次启动（含旧方向设置 v1=90 迁移）+ 原生桥交互 + 设置/机型/参考表/历史 bug
  migrated 已迁移用户（v2=1）：旧设置不再被重置，机型/方向/镜像持久化生效
  webcam   没有原生桥：网页相机测光、自动测距、一键自动的兜底与超时回退
产物：selftest/selftest.txt（全部结果）、selftest/dump-*.html（各场景 DOM dump）
Chrome 需要 --no-sandbox（在 DSH 沙箱里还要 danger-full-access 才能起 mojo 管道）。

历史 bug 覆盖（2.0.1~2.0.33）见 apk-build/README.md 的「回归测试清单」。
"""
import html as html_mod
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
SRC = os.path.join(BUILD, "..", "www", "index.html")
RESULT = os.path.join(HERE, "selftest.txt")
CHROME = os.environ.get("CHROME_PATH") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"

COMMON_HEAD = r"""
<script>
window.__errors = [];
window.__rejections = [];
window.__consoleErrors = [];
window.__calls = [];
window.onerror = function (m) { window.__errors.push(String(m)); };
window.addEventListener('unhandledrejection', function (e) {
  window.__rejections.push(String((e.reason && e.reason.message) || e.reason));
});
(function () {
  var ce = console.error;
  console.error = function () {
    window.__consoleErrors.push([].slice.call(arguments).join(' '));
    try { ce.apply(console, arguments); } catch (e) {}
  };
})();
"""

NATIVE_HEAD = r"""
(function () {
  var names = ['showMeter', 'updateMeterRect', 'setMeterVisible', 'setMeterRotation', 'setMeterMirror', 'hideMeter', 'aiRequest', 'captureMeterFrame', 'captureCardFrame', 'saveCardImage', 'hasCameraPermission', 'requestCameraPermission', 'openAppSettings', 'setScanSwipeActive', 'setMeterGuide', 'vibrate'];
  var impl = {};
  names.forEach(function (n) {
    impl[n] = function () {
      window.__calls.push({ m: n, a: [].slice.call(arguments) });
      if (n === 'showMeter') { return true; }
      if (n === 'setScanSwipeActive') { window.__scanSwipeActive = !!arguments[0]; return; }
      if (n === 'setMeterGuide') { window.__meterGuide = String(arguments[0] || ''); return; }
      if (n === 'hasCameraPermission') { return window.__camPermGranted !== false; }
      if (n === 'requestCameraPermission') {
        window.__camPermGranted = true;
        setTimeout(function () { if (window.Mini99_onCameraPermission) window.Mini99_onCameraPermission(true); }, 0);
        return;
      }
      if (n === 'openAppSettings') { window.__openAppSettingsCalls = (window.__openAppSettingsCalls || 0) + 1; return; }
      if (n === 'captureMeterFrame') {
        // 2.0.36 假抓帧：下一拍用 window.__fakeAiFrame 回调
        var cid = arguments[0];
        setTimeout(function () {
          if (window.Mini99_onAiFrame) { window.Mini99_onAiFrame(cid, window.__fakeAiFrame || ''); }
        }, 0);
        return;
      }
      if (n === 'captureCardFrame') {
        // 2.0.38 卡片假抓帧（取景孔裁切）：用 window.__fakeCardFrame 回调；__cardFrameDelay 可模拟慢抓帧
        var ccid = arguments[0];
        setTimeout(function () {
          if (window.Mini99_onAiFrame) { window.Mini99_onAiFrame(ccid, window.__fakeCardFrame || ''); }
        }, window.__cardFrameDelay || 0);
        return;
      }
      if (n === 'aiRequest') {
        // 2.0.36 假 AI 请求：只记录，不联网；由测试调用 Mini99_onAiResponse 回包
        window.__lastAi = { id: arguments[0], url: arguments[1], headers: arguments[2], body: arguments[3] };
        window.__aiCalls = (window.__aiCalls || 0) + 1;
        return;
      }
      if (n === 'saveCardImage') {
        // 2.0.37 假保存：只记录，不写文件；由测试调用 Mini99_onCardSaved 回包
        window.__lastCardSave = { id: arguments[0], dataUrl: arguments[1], filename: arguments[2] };
        return;
      }
    };
  });
  // 旧桥（setMeterLegacy / setMeterFov / getDeviceModel ...）任何调用都会被记为 unknown
  window.Mini99Native = new Proxy(impl, {
    get: function (t, p) {
      if (p in t) { return t[p]; }
      return function () { window.__calls.push({ m: String(p), a: [].slice.call(arguments), unknown: true }); };
    }
  });
})();
(function () {
  try {
    Object.defineProperty(window, 'devicePixelRatio', { get: function () { return 2; }, configurable: true });
  } catch (e) {}
})();
try { localStorage.setItem('mini99_meter_rot_v1', '90'); } catch (e) {}
</script>
"""

MIGRATED_HEAD = r"""
(function () {
  var names = ['showMeter', 'updateMeterRect', 'setMeterVisible', 'setMeterRotation', 'setMeterMirror', 'hideMeter', 'aiRequest', 'captureMeterFrame', 'captureCardFrame', 'saveCardImage', 'hasCameraPermission', 'requestCameraPermission', 'openAppSettings', 'setScanSwipeActive', 'setMeterGuide', 'vibrate'];
  var impl = {};
  names.forEach(function (n) {
    impl[n] = function () {
      window.__calls.push({ m: n, a: [].slice.call(arguments) });
      if (n === 'showMeter') { return true; }
    };
  });
  window.Mini99Native = new Proxy(impl, {
    get: function (p, k) {
      if (k in p) { return p[k]; }
      return function () { window.__calls.push({ m: String(k), a: [].slice.call(arguments), unknown: true }); };
    }
  });
})();
try {
  localStorage.setItem('mini99_meter_rot_v2', '1');
  localStorage.setItem('mini99_meter_rot_v1', '90');
  localStorage.setItem('mini99_meter_mirror_v1', '1');
  localStorage.setItem('mini99_model_v3', 'wide400');
  localStorage.setItem('mini99_ai_fold', '1');
} catch (e) {}
</script>
"""

WEBCAM_HEAD = r"""
(function () {
  function makeStream() {
    var c = document.createElement('canvas');
    c.width = 16;
    c.height = 16;
    // 2.0.38：假摄像头必须持续产帧（canvas.captureStream 只在画布被绘制时出帧），否则卡片抓不到测光画面
    var g2 = c.getContext('2d');
    var fn = 0;
    setInterval(function () {
      fn++;
      g2.fillStyle = (fn % 2) ? '#88aaff' : '#ffcc88';
      g2.fillRect(0, 0, 16, 16);
    }, 100);
    var stream = c.captureStream(1);
    var t = stream.getVideoTracks()[0];
    if (t) {
      t.__settings = {};
      t.__caps = {};
      try {
        Object.defineProperty(t, 'getCapabilities', {
          value: function () { return t.__caps; },
          configurable: true
        });
      } catch (e) {}
      try {
        Object.defineProperty(t, 'getSettings', {
          value: function () {
            var s = {};
            for (var k in t.__settings) { s[k] = t.__settings[k]; }
            if (typeof t.__fd === 'number') { s.focusDistance = t.__fd; }
            return s;
          },
          configurable: true
        });
      } catch (e) {}
    }
    window.__streams.push(stream);
    return stream;
  }
  window.__streams = [];
  window.__camCfg = { caps: {}, settings: {} };
  var gum = function () {
    var s = makeStream();
    var t = s.getVideoTracks()[0];
    var cfg = window.__camCfg;
    if (t) {
      t.__caps = cfg.caps;
      for (var k in cfg.settings) { t.__settings[k] = cfg.settings[k]; }
    }
    return Promise.resolve(s);
  };
  try {
    if (!navigator.mediaDevices) {
      Object.defineProperty(navigator, 'mediaDevices', { value: { getUserMedia: gum }, configurable: true });
    } else {
      navigator.mediaDevices.getUserMedia = gum;
    }
  } catch (e) {}
  // 2.0.37：无头 Chrome 里真的点 <a download>（1MB data URL）会卡住 —— 拦截为记录，测试只断言下载意图
  window.__downloads = [];
  var origAnchorClick = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () {
    if (this.hasAttribute('download')) {
      window.__downloads.push({ href: this.href, download: this.getAttribute('download') || '' });
      return;
    }
    return origAnchorClick.apply(this, arguments);
  };
})();
try {
  localStorage.setItem('mini99_meter_rot_v2', '1');
  localStorage.setItem('mini99_meter_rot_v1', '-1');
} catch (e) {}
</script>
"""

COMMON_BODY_TOP = r"""
<pre id="selftest" style="font:12px/1.5 monospace;white-space:pre-wrap;padding:12px;background:#111;color:#0f0"></pre>
<script>
(async function () {
  var lines = [], fails = 0;
  function t(name, ok, extra) {
    lines.push((ok ? 'PASS ' : 'FAIL ') + name + (extra ? (' [' + extra + ']') : ''));
    if (!ok) fails++;
    var pe = document.getElementById('selftest');
    if (pe) pe.textContent = lines.join('\n');
  }
  function $(id) { return document.getElementById(id); }
  function calls() { return window.__calls || []; }
  function callsOf(m) { return calls().filter(function (c) { return c.m === m; }); }
  function frame() {
    return new Promise(function (r) {
      var done = false;
      function fin() { if (!done) { done = true; r(); } }
      requestAnimationFrame(function () { requestAnimationFrame(fin); });
      setTimeout(fin, 150);
    });
  }
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function finish() {
    var out = lines.join('\n');
    out += '\n' + (fails ? ('FAILED ' + fails) : ('ALL PASS (' + lines.length + ')'));
    $('selftest').textContent = out;
  }
"""

FRESH_BODY = COMMON_BODY_TOP + r"""
  function arStr() { return (getComputedStyle(document.documentElement).getPropertyValue('--frame-ar') || '').trim(); }
  function ar() {
    var s = arStr(), p = s.split('/');
    if (p.length !== 2) return -1;
    var a = parseFloat(p[0]), b = parseFloat(p[1]);
    return (a > 0 && b > 0) ? (a / b) : -1;
  }
  function near(v, want, eps) { return Math.abs(v - want) < (eps || 0.01); }
  function rot(deg) { window.Mini99_onDeviceRot(deg); }
  function setModel(key) { var sel = $('modelSel'); sel.value = key; sel.dispatchEvent(new Event('change')); }
  function boxRatio() {
    var el = $('camwrap');
    var w = parseFloat(el.style.width), h = parseFloat(el.style.height);
    return (w > 0 && h > 0) ? (w / h) : -1;
  }
  try {
    // ---- 2.0.45 开场音效：2.36s 短版实机「快门+出纸」（CC0 录音内嵌，自动播放需 Chrome --autoplay-policy=no-user-gesture-required） ----
    await sleep(250);
    t('2.0.45 开场音效开关默认开启、可写 localStorage', !!$('showSplashSound') && $('showSplashSound').checked === true && splashSoundOn() === true);
    t('2.0.45 开场动画内嵌短版实机「快门+出纸」MP3 并已自动播放（时长约 2.36s）',
      !!splashAudio && splashAudio.src.indexOf('data:audio/mpeg;base64,') === 0 && splashAudio.paused === false &&
      splashAudio.duration > 2.2 && splashAudio.duration < 2.6, splashAudio ? ('paused=' + splashAudio.paused + ' dur=' + splashAudio.duration) : 'no audio');
    t('2.0.45 音效已剪短：开场恢复原来的 2.6s，不再延长到 7.8s，也不再有放不下的出纸文案切换',
      SPLASH_MS_BASE === 2600 && typeof SPLASH_MS_SOUND === 'undefined' && typeof SPLASH_TEXT_MS === 'undefined' &&
      typeof splashTextTimer === 'undefined' && splashTimer !== null &&
      !!$('splash') && $('splash').classList.contains('on') && $('pfoot').textContent === '正在显影…',
      'base=' + SPLASH_MS_BASE + ' pfoot=' + ($('pfoot') ? $('pfoot').textContent : 'none'));
    $('splash').click();
    await sleep(30);
    t('2.0.45 点按跳过立即停止开场音效并淡出', !!splashAudio && splashAudio.paused === true && $('splash').classList.contains('hide'));
    await sleep(500);
    t('2.0.45 跳过后开场动画节点已移除', !$('splash'));
    // ---- 2.0.48 动效优化：入场错峰、按压反馈、设置面板进出、reduced-motion 静态/动态检查 ----
    var hdStyle = getComputedStyle(document.querySelector('header .hd'));
    var heroEl = document.querySelector('.shell > .hero');
    var heroStyle = getComputedStyle(heroEl);
    var secondEl = document.querySelector('.shell > *:nth-child(2)');
    var secondStyle = getComputedStyle(secondEl);
    var motionMs = function (s) { return parseFloat(s) * (String(s).indexOf('ms') >= 0 ? 1 : 1000); };
    t('2.0.48 开场结束后触发一次性页面入场：body.ui-enter，标题栏 uiFade、首卡 uiRise、第二卡错峰 45ms',
      document.body.classList.contains('ui-enter') && hdStyle.animationName === 'uiFade' && heroStyle.animationName === 'uiRise' &&
      secondStyle.animationName === 'uiRise' && near(motionMs(secondStyle.animationDelay), 45, 2) &&
      near(motionMs(heroStyle.animationDuration), 420, 5),
      'hd=' + hdStyle.animationName + ' hero=' + heroStyle.animationName + ' delay=' + secondStyle.animationDelay + ' dur=' + heroStyle.animationDuration);
    t('2.0.48 页面入场总时长克制（最后一张卡 225ms 延迟 + 420ms ≈ 0.65s，不拖住操作）',
      near(motionMs(getComputedStyle(document.querySelector('.shell > *:nth-child(6)')).animationDelay), 225, 2) && motionMs(heroStyle.animationDuration) <= 450);
    var gearStyle = getComputedStyle($('gearBtn'));
    var trackStyle = getComputedStyle(document.querySelector('.switch .track'));
    var knobStyle = getComputedStyle(document.querySelector('.switch .track'), '::after');
    t('2.0.48 按压反馈用独立 scale 属性（静止态 transition 150ms）；开关轨道/滑块只过渡 background-color / transform',
      gearStyle.transitionProperty.indexOf('scale') >= 0 && near(motionMs(gearStyle.transitionDuration.split(',')[0]), 150, 90) &&
      trackStyle.transitionProperty === 'background-color' && knobStyle.transitionProperty === 'transform',
      'gear=' + gearStyle.transitionProperty + ' / ' + gearStyle.transitionDuration + ' track=' + trackStyle.transitionProperty + ' knob=' + knobStyle.transitionProperty);
    var sheetEl = $('settingsSheet'), sheetCard = sheetEl.querySelector('.sheetCard');
    $('gearBtn').click();
    await sleep(30);
    t('2.0.48 设置面板从底部进入：sheetUp + ease-out 曲线',
      sheetEl.classList.contains('on') && !sheetEl.classList.contains('closing') && getComputedStyle(sheetCard).animationName === 'sheetUp');
    window.__closeSettings();
    await sleep(25);
    t('2.0.48 关闭设置先从底部退回（closing + sheetDown，160ms 短于进入 280ms），aria-hidden 立即置 true、滚动锁立即解除',
      sheetEl.classList.contains('on') && sheetEl.classList.contains('closing') &&
      getComputedStyle(sheetCard).animationName === 'sheetDown' && sheetEl.getAttribute('aria-hidden') === 'true' && !document.body.classList.contains('sheetopen') &&
      near(motionMs(getComputedStyle(sheetCard).animationDuration), 160, 5));
    await sleep(220);
    t('2.0.48 退出动画结束后设置面板 on/closing 清理干净，可再次打开',
      !sheetEl.classList.contains('on') && !sheetEl.classList.contains('closing'));
    $('gearBtn').click(); await sleep(25);
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    await sleep(25);
    t('2.0.48 Escape 可关闭设置面板（走同一退出动画）', sheetEl.classList.contains('closing') && sheetEl.getAttribute('aria-hidden') === 'true');
    await sleep(220);
    t('2.0.48 Escape 退出后设置面板已收起', !sheetEl.classList.contains('on') && !sheetEl.classList.contains('closing'));
    var popRuleOK = false;
    try { popRuleOK = /@keyframes pop\{from\{transform:translateY\(6px\) scale\(\.98\);opacity:0\}/.test(document.querySelector('style').textContent); } catch (e) {}
    t('2.0.48 居中弹窗 pop 改为轻微上移 + 0.98→1（不再从 0.92 弹大）', popRuleOK);
    // ---- 2.0.49 设置：开场相框图片（相册选图 → 居中裁剪 4:3 / 压缩 / localStorage / 预览 / 恢复默认） ----
    t('2.0.49 设置含开场相框图片控件：选择图片按钮、隐藏 image/* 文件输入、默认未设置、预览区隐藏',
      !!$('splashPickBtn') && !!$('splashFile') && $('splashFile').accept === 'image/*' && !localStorage.getItem('mini99_splash_photo') &&
      readSplashPhoto() === '' && getComputedStyle($('splashPickState')).display === 'none' && !$('splashPickPreview').getAttribute('src'),
      $('splashPickBtn') ? $('splashPickBtn').textContent : 'no button');
    var _origFileClick = $('splashFile').click, _fileClicked = false;
    $('splashFile').click = function () { _fileClicked = true; };
    $('splashPickBtn').click();
    $('splashFile').click = _origFileClick;
    t('2.0.49 点「选择图片」会触发隐藏文件输入的 click（WebChromeClient.onShowFileChooser 原生接住）', _fileClicked);
    var _tc = document.createElement('canvas'); _tc.width = 2000; _tc.height = 500;
    var _tg = _tc.getContext('2d'); _tg.fillStyle = '#e11d48'; _tg.fillRect(0, 0, 1000, 500); _tg.fillStyle = '#2563eb'; _tg.fillRect(1000, 0, 1000, 500);
    var _blob = await new Promise(function (resolve) { _tc.toBlob(resolve, 'image/png'); });
    var _dt = new DataTransfer(); _dt.items.add(new File([_blob], 'wide-test.png', { type: 'image/png' }));
    $('splashFile').files = _dt.files; $('splashFile').dispatchEvent(new Event('change'));
    var _wait = 0; while (_wait < 2500 && ($('splashPickBtn').disabled || !localStorage.getItem('mini99_splash_photo'))) { await sleep(50); _wait += 50; }
    var _saved = localStorage.getItem('mini99_splash_photo') || '';
    var _pimg = null;
    try { _pimg = await new Promise(function (resolve, reject) { var _i = new Image(); _i.onload = function () { resolve(_i); }; _i.onerror = reject; _i.src = _saved; }); } catch (e) {}
    t('2.0.49 选宽图→居中裁剪为 4:3、压缩成 960×720 JPEG，存入 localStorage（体积受控）',
      _saved.indexOf('data:image/jpeg;base64,') === 0 && _saved.length > 3000 && _saved.length < 400000 && readSplashPhoto() === _saved &&
      !!_pimg && _pimg.naturalWidth === 960 && _pimg.naturalHeight === 720,
      'len=' + _saved.length + ' dim=' + (_pimg ? (_pimg.naturalWidth + 'x' + _pimg.naturalHeight) : 'none'));
    var _cropOK = false;
    if (_pimg) {
      var _cc = document.createElement('canvas'); _cc.width = 960; _cc.height = 720;
      var _cg = _cc.getContext('2d'); _cg.drawImage(_pimg, 0, 0);
      var _l = _cg.getImageData(240, 360, 1, 1).data, _r = _cg.getImageData(720, 360, 1, 1).data;
      _cropOK = _l[0] > 160 && _l[2] < 110 && _r[2] > 160 && _r[0] < 110;
    }
    t('2.0.49 宽图按中心裁剪：左半红、右半蓝，保留中间主体而不是拉伸变形', _cropOK);
    t('2.0.49 选图后：预览区显示 960×720 缩略图、按钮恢复可用、提示「已设为开场相框图片」',
      getComputedStyle($('splashPickState')).display === 'flex' && $('splashPickPreview').getAttribute('src') === _saved &&
      !$('splashPickBtn').disabled && $('splashPickBtn').textContent === '选择图片' && $('toast').textContent.indexOf('已设为开场相框图片') >= 0,
      $('toast').textContent);
    $('splashPhotoReset').click(); await sleep(30);
    t('2.0.49 点「恢复默认」：清除 localStorage、隐藏预览、去掉预览 src',
      !localStorage.getItem('mini99_splash_photo') && readSplashPhoto() === '' &&
      getComputedStyle($('splashPickState')).display === 'none' && !$('splashPickPreview').getAttribute('src'));
    var _dt2 = new DataTransfer(); _dt2.items.add(new File(['not an image'], 'fake.txt', { type: 'text/plain' }));
    $('splashFile').files = _dt2.files; $('splashFile').dispatchEvent(new Event('change'));
    await sleep(80);
    t('2.0.49 非图片文件被拒绝、不写入存储、按钮恢复可用并给出提示',
      !localStorage.getItem('mini99_splash_photo') && !$('splashPickBtn').disabled && $('toast').textContent.indexOf('请选择图片文件') >= 0,
      $('toast').textContent);
    $('showSplashSound').checked = false; $('showSplashSound').dispatchEvent(new Event('change'));
    t('2.0.45 关闭开场音效写入 mini99_splash_sound=0', localStorage.getItem('mini99_splash_sound') === '0' && splashSoundOn() === false);
    $('showSplashSound').checked = true; $('showSplashSound').dispatchEvent(new Event('change'));
    t('2.0.45 再打开写回 mini99_splash_sound=1', localStorage.getItem('mini99_splash_sound') === '1' && splashSoundOn() === true);
    // ---- 2.0.46 设置：AI 摄影助手 & 取景框下诊断小字 显示/隐藏（放在倒计时模块下面） ----
    var docFollowing = function (a, b) { return !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING); };
    t('2.0.46 设置新增 AI 摄影助手 / 取景框下小字 两个开关，默认开启且位于倒计时模块之后、开场动画之前',
      !!$('showAiBox') && !!$('showFrameDbg') && $('showAiBox').checked === true && $('showFrameDbg').checked === true &&
      docFollowing($('showTimer'), $('showAiBox')) && docFollowing($('showAiBox'), $('showFrameDbg')) && docFollowing($('showFrameDbg'), $('showSplash')) &&
      $('aiBox').style.display !== 'none' && $('meterDbg').style.display !== 'none' && $('scanDbg').style.display !== 'none');
    $('showAiBox').checked = false; $('showAiBox').dispatchEvent(new Event('change'));
    t('2.0.46 关闭 AI 摄影助手：首页 #aiBox 隐藏并持久化，设置里的 AI 配置区仍保留',
      $('aiBox').style.display === 'none' && localStorage.getItem('mini99_mod_showAiBox') === '0' && !!$('aiCfgBody') && !!$('aiAsk'));
    t('2.0.46 隐藏 AI 面板不影响其它模块与滤镜条', $('secMeter').style.display !== 'none' && $('secTimer').style.display !== 'none' && $('filterChips').children.length >= 7);
    $('showAiBox').checked = true; $('showAiBox').dispatchEvent(new Event('change'));
    t('2.0.46 再打开 AI 摄影助手：首页面板恢复显示',
      $('aiBox').style.display !== 'none' && localStorage.getItem('mini99_mod_showAiBox') === '1');
    $('meterDbg').textContent = '取景：f/12.7 · 测试小字'; $('scanDbg').textContent = '取景：f/12.7 · 测试小字';
    $('showFrameDbg').checked = false; $('showFrameDbg').dispatchEvent(new Event('change'));
    t('2.0.46 关闭取景框下小字：测光框/一键自动扫描框下的诊断小字同时隐藏并持久化',
      $('meterDbg').style.display === 'none' && $('scanDbg').style.display === 'none' && localStorage.getItem('mini99_mod_showFrameDbg') === '0');
    t('2.0.46 隐藏取景诊断小字不隐藏测光/对焦卡片和主读数',
      $('secMeter').style.display !== 'none' && $('secDist').style.display !== 'none' && $('readout').style.display !== 'none' && $('heroGeo').style.display !== 'none');
    $('showFrameDbg').checked = true; $('showFrameDbg').dispatchEvent(new Event('change'));
    t('2.0.46 再打开取景框下小字：两处诊断文字恢复显示、内容仍在',
      $('meterDbg').style.display !== 'none' && $('scanDbg').style.display !== 'none' &&
      $('meterDbg').textContent.indexOf('测试小字') >= 0 && $('scanDbg').textContent.indexOf('测试小字') >= 0 &&
      localStorage.getItem('mini99_mod_showFrameDbg') === '1');
    // ---- 2.0.47 底部「参考表 · 换算 · 注意事项」标题自动居中 ----
    var refSummary = document.querySelector('details summary');
    var refStyle = refSummary ? getComputedStyle(refSummary) : null;
    t('2.0.47 底部参考表标题自动居中：text-align:center、占满容器宽度、无固定左右外边距',
      !!refSummary && !!refStyle && refStyle.textAlign === 'center' && refStyle.display === 'block' &&
      Math.abs(refSummary.getBoundingClientRect().width - refSummary.parentElement.clientWidth) < 2 &&
      refSummary.textContent.indexOf('参考表 · 换算 · 注意事项') >= 0 &&
      refSummary.textContent.trim() === '参考表 · 换算 · 注意事项',
      refStyle ? ('align=' + refStyle.textAlign + ' display=' + refStyle.display + ' w=' + refSummary.getBoundingClientRect().width) : 'no summary');
    t('2.0.47 展开参考表后正文仍按原样左对齐（只改标题，不动表格/注意事项）',
      (function () { var d = refSummary.parentElement; var was = d.open; d.open = true; var ta = getComputedStyle(d.querySelector('.refhead')).textAlign; d.open = was; return ta !== 'center'; })());
    // ---- 2.0.52 设置：相机权限状态检查 / 主动申请 / 系统设置 / 用途备注 ----
    window.__camPermGranted = false;
    refreshCameraPermission();
    t('2.0.52 设置含「相机权限」状态行与下方备注：未开启时 badge=未开启/no、按钮=开启权限、显示系统设置',
      !!$('camPermBadge') && !!$('camPermBtn') && !!$('camPermNote') && !!$('camPermSysBtn') &&
      $('camPermBadge').textContent === '未开启' && $('camPermBadge').classList.contains('no') &&
      $('camPermBtn').textContent === '开启权限' && $('camPermSysBtn').style.display !== 'none' &&
      $('camPermNote').textContent.indexOf('为什么需要相机权限') >= 0,
      $('camPermBadge') ? $('camPermBadge').textContent + ' / ' + $('camPermBtn').textContent : 'no badge');
    t('2.0.52 备注说明为什么开：自动测距读镜头对焦距离、自动测光读曝光参数、AI/取景要预览；未开启会提示原生相机出错；画面默认只在本机，AI 发送取景时才发缩略图',
      $('camPermNote').textContent.indexOf('自动测距') >= 0 && $('camPermNote').textContent.indexOf('对焦距离') >= 0 &&
      $('camPermNote').textContent.indexOf('自动测光') >= 0 && $('camPermNote').textContent.indexOf('曝光参数') >= 0 &&
      $('camPermNote').textContent.indexOf('原生相机出错') >= 0 && $('camPermNote').textContent.indexOf('发送取景画面') >= 0 &&
      $('camPermNote').textContent.indexOf('缩略图') >= 0 && $('camPermNote').textContent.indexOf('服务商') >= 0);
    var _openBefore = window.__openAppSettingsCalls || 0;
    $('camPermSysBtn').click();
    t('2.0.52 点「系统设置」调用原生 openAppSettings（去应用权限页）', (window.__openAppSettingsCalls || 0) === _openBefore + 1);
    var _reqBefore = callsOf('requestCameraPermission').length;
    $('camPermBtn').click(); await sleep(30);
    t('2.0.52 点「开启权限」调用原生 requestCameraPermission；授权回调后：badge=已开启/ok、按钮=重新检查、隐藏系统设置',
      callsOf('requestCameraPermission').length === _reqBefore + 1 && window.__camPermGranted === true &&
      $('camPermBadge').textContent === '已开启' && $('camPermBadge').classList.contains('ok') &&
      $('camPermBtn').textContent === '重新检查' && $('camPermSysBtn').style.display === 'none',
      $('camPermBadge').textContent + ' / ' + $('camPermBtn').textContent);
    t('2.0.52 已开启时再点「重新检查」只调用 hasCameraPermission，不再发起权限申请',
      (function () { var before = callsOf('requestCameraPermission').length, hasBefore = callsOf('hasCameraPermission').length; $('camPermBtn').click(); return callsOf('requestCameraPermission').length === before && callsOf('hasCameraPermission').length > hasBefore; })());
    window.__camPermGranted = false; $('gearBtn').click(); await sleep(30);
    t('2.0.52 每次打开设置面板都会重新检测权限：未授权立即显示未开启/no', $('settingsSheet').classList.contains('on') &&
      $('camPermBadge').textContent === '未开启' && $('camPermBadge').classList.contains('no'));
    window.Mini99_onCameraPermission(true);
    t('2.0.52 原生回调 Mini99_onCameraPermission(true) 会实时刷新设置里的状态与按钮',
      $('camPermBadge').textContent === '已开启' && $('camPermBadge').classList.contains('ok') && $('camPermBtn').textContent === '重新检查');
    window.__closeSettings(); await sleep(220);
    t('2.0.52 设置面板正常收起', !$('settingsSheet').classList.contains('on'));
    window.__camPermGranted = true; refreshCameraPermission();
    // ---- 2.0.57 一键自动背景：默认原来的深色遮罩；仍可在设置里更换相册自定义背景/恢复默认；参考图动态圆环已删除 ----
    $('scanDbg').textContent = '';
    t('2.0.57 默认恢复原来的深色遮罩+白卡：设置里已无「一键自动背景」开关、无参考图动态圆环元素/脚本/样式；#autoScan 半透明黑底、scanCard 白底、取景框无圆角、背景层隐藏',
      !$('showScanBg') && !$('autoScan').classList.contains('hasCustom') &&
      getComputedStyle($('autoScan')).backgroundColor === 'rgba(0, 0, 0, 0.55)' &&
      getComputedStyle($('scanBgAnim')).display === 'none' && getComputedStyle($('scanBgAnim')).animationName === 'none' &&
      getComputedStyle($('scanCard')).backgroundColor === 'rgb(255, 255, 255)' &&
      getComputedStyle($('scanVideoWrap')).borderRadius === '0px' &&
      !document.querySelector('svg.scanBgSvg') && !document.querySelector('.scanRingWave') &&
      typeof scanBgOn === 'undefined' && typeof applyScanBg === 'function' && typeof scanBgImgUrl === 'function' &&
      $('autoScan').style.backgroundImage === '' && !localStorage.getItem('mini99_scan_bg'),
      'bg=' + getComputedStyle($('autoScan')).backgroundColor + ' card=' + getComputedStyle($('scanCard')).backgroundColor + ' anim=' + getComputedStyle($('scanBgAnim')).animationName);
    $('autoScan').classList.add('on');
    t('2.0.57 一键自动打开时默认仍是原来的深色遮罩+白卡；取景视频/标签还在，背景层隐藏且无任何动画',
      getComputedStyle($('autoScan')).display === 'flex' && getComputedStyle($('autoScan')).backgroundColor === 'rgba(0, 0, 0, 0.55)' &&
      getComputedStyle($('scanCard')).backgroundColor === 'rgb(255, 255, 255)' && getComputedStyle($('scanVideoWrap')).borderRadius === '0px' &&
      getComputedStyle($('scanBgAnim')).display === 'none' && getComputedStyle($('scanBgAnim')).animationName === 'none' &&
      !!$('scanVideo') && !!document.querySelector('.scanLabel'));
    $('autoScan').classList.remove('on');
    t('2.0.57 设置里保留「一键自动背景图」+「更换背景」/隐藏 image/* 输入/默认隐藏「恢复默认」；初始无自定义图、预览条隐藏、无参考图开关',
      !!$('scanBgPickBtn') && !!$('scanBgFile') && $('scanBgFile').accept === 'image/*' && !!$('scanBgResetBtn') &&
      $('scanBgResetBtn').style.display === 'none' && !localStorage.getItem('mini99_scan_bg_img') && scanBgImgUrl() === '' &&
      getComputedStyle($('scanBgPickState')).display === 'none' && !$('showScanBg') &&
      $('settingsSheet').textContent.indexOf('一键自动背景图') >= 0 && $('settingsSheet').textContent.indexOf('默认是原来的深色遮罩') >= 0 &&
      $('settingsSheet').textContent.indexOf('心形圆环') < 0);
    var _bgFileClick = $('scanBgFile').click, _bgClicked = false;
    $('scanBgFile').click = function () { _bgClicked = true; };
    $('scanBgPickBtn').click();
    $('scanBgFile').click = _bgFileClick;
    t('2.0.57 点「更换背景」触发隐藏文件输入 click（复用已实现的原生相册选择器）', _bgClicked);
    var _bc = document.createElement('canvas'); _bc.width = 2000; _bc.height = 1000;
    var _bg2d = _bc.getContext('2d'); _bg2d.fillStyle = '#f97316'; _bg2d.fillRect(0, 0, 1000, 1000); _bg2d.fillStyle = '#0ea5e9'; _bg2d.fillRect(1000, 0, 1000, 1000);
    var _bblob = await new Promise(function (resolve) { _bc.toBlob(resolve, 'image/png'); });
    var _bdt = new DataTransfer(); _bdt.items.add(new File([_bblob], 'bg-2000x1000.png', { type: 'image/png' }));
    $('scanBgFile').files = _bdt.files; $('scanBgFile').dispatchEvent(new Event('change'));
    var _bwait = 0; while (_bwait < 2500 && ($('scanBgPickBtn').disabled || !localStorage.getItem('mini99_scan_bg_img'))) { await sleep(50); _bwait += 50; }
    var _savedBg = localStorage.getItem('mini99_scan_bg_img') || '';
    var _bimg = null;
    try { _bimg = await new Promise(function (resolve, reject) { var _i = new Image(); _i.onload = function () { resolve(_i); }; _i.onerror = reject; _i.src = _savedBg; }); } catch (e) {}
    t('2.0.57 从相册选 2000×1000 宽图→保持原比例压到最长边 1600（1600×800 JPEG，不裁切不变形），存入 localStorage mini99_scan_bg_img',
      _savedBg.indexOf('data:image/jpeg;base64,') === 0 && _savedBg.length > 2000 && _savedBg.length < 400000 &&
      scanBgImgUrl() === _savedBg && !!_bimg && _bimg.naturalWidth === 1600 && _bimg.naturalHeight === 800,
      'len=' + _savedBg.length + ' dim=' + (_bimg ? (_bimg.naturalWidth + 'x' + _bimg.naturalHeight) : 'none'));
    t('2.0.57 选自定义图后：设置里出现预览缩略图+恢复默认按钮；#autoScan/背景层加 hasCustom，自定义 JPEG 静态 cover 铺满（无动画），相框白边圆角',
      getComputedStyle($('scanBgPickState')).display === 'flex' && $('scanBgPickPreview').getAttribute('src') === _savedBg &&
      $('scanBgResetBtn').style.display !== 'none' && $('autoScan').classList.contains('hasCustom') &&
      $('scanBgAnim').classList.contains('hasCustom') && getComputedStyle($('scanBgAnim')).display !== 'none' &&
      $('scanBgAnim').style.backgroundImage.indexOf('data:image/jpeg') >= 0 &&
      getComputedStyle($('scanBgAnim')).backgroundImage.indexOf('data:image/jpeg') >= 0 &&
      getComputedStyle($('scanBgAnim')).backgroundSize.indexOf('cover') >= 0 &&
      getComputedStyle($('scanBgAnim')).animationName === 'none' &&
      getComputedStyle($('scanCard')).backgroundColor === 'rgba(0, 0, 0, 0)' &&
      getComputedStyle($('scanVideoWrap')).borderRadius === '20px' && !$('scanBgPickBtn').disabled &&
      !$('showScanBg'),
      getComputedStyle($('scanBgAnim')).backgroundSize + ' / ' + getComputedStyle($('scanBgAnim')).backgroundImage.slice(0, 44));
    $('autoScan').classList.add('on');
    t('2.0.57 选自定义图后一键自动：#autoScan 洋红兜底 + 相册图铺满相框外（静态），白边圆角取景框、视频/标签还在',
      getComputedStyle($('autoScan')).display === 'flex' && getComputedStyle($('scanBgAnim')).display !== 'none' &&
      getComputedStyle($('autoScan')).backgroundColor === 'rgb(239, 55, 206)' &&
      getComputedStyle($('scanVideoWrap')).borderRadius === '20px' &&
      getComputedStyle($('scanBgAnim')).animationName === 'none' &&
      !!$('scanVideo') && !!document.querySelector('.scanLabel'));
    $('scanBgResetBtn').click(); await sleep(30);
    t('2.0.57 点「恢复默认」：删除自定义图与预览、隐藏恢复按钮，清空行内背景并移除 hasCustom，回到原来的深色遮罩+白卡（不是心形圆环）',
      !localStorage.getItem('mini99_scan_bg_img') && scanBgImgUrl() === '' &&
      !$('autoScan').classList.contains('hasCustom') && !$('scanBgAnim').classList.contains('hasCustom') &&
      $('scanBgAnim').style.backgroundImage === '' && getComputedStyle($('scanBgAnim')).display === 'none' &&
      getComputedStyle($('autoScan')).backgroundColor === 'rgba(0, 0, 0, 0.55)' &&
      getComputedStyle($('scanCard')).backgroundColor === 'rgb(255, 255, 255)' &&
      getComputedStyle($('scanVideoWrap')).borderRadius === '0px' &&
      getComputedStyle($('scanBgPickState')).display === 'none' && $('scanBgResetBtn').style.display === 'none' &&
      $('toast').textContent.indexOf('深色遮罩') >= 0, $('toast').textContent);
    $('autoScan').classList.remove('on');
    var _bdt2 = new DataTransfer(); _bdt2.items.add(new File(['not an image'], 'fake.txt', { type: 'text/plain' }));
    $('scanBgFile').files = _bdt2.files; $('scanBgFile').dispatchEvent(new Event('change'));
    await sleep(80);
    t('2.0.57 非图片文件被拒绝、不写入背景存储、按钮恢复可用并提示',
      !localStorage.getItem('mini99_scan_bg_img') && !$('scanBgPickBtn').disabled && $('toast').textContent.indexOf('请选择图片文件') >= 0,
      $('toast').textContent);
    // ---- 2.0.61 网络资料测光类型：重新设计辅助线（center / global）+ 新增「对应测光算法」开关 ----
    var _mgGuides = [].slice.call(document.querySelectorAll('.meterGuide'));
    try{ localStorage.removeItem('mini99_meter_guide'); localStorage.removeItem('mini99_meter_algo'); }catch(e){}
    try{ if(typeof meterActive !== 'undefined' && meterActive) meterHide(); if(typeof meterKind !== 'undefined' && meterKind) stopAutoMeter(); }catch(e){}
    $('showMeterGuide').checked = true; $('showMeterAlgo').checked = false;
    setModel('mini99'); setEV(12); meterAlgoZone = null; applyMeterGuides(); await sleep(10);
    t('2.0.61 网络资料证据映射：mini99=center、sq6=global 共 2 款；其余 12 款不做映射（angle 一律无映射）；证据对象带原文/URL/可信度；旧官方空映射与旧三型图样不再存在',
      JSON.stringify(METER_GUIDE_BY_MODEL) === JSON.stringify({ mini99: 'center', sq6: 'global' }) &&
      Object.keys(MODELS).length === 14 &&
      Object.keys(MODELS).every(function(k){ var want = (k === 'mini99') ? 'center' : ((k === 'sq6') ? 'global' : null); return meterGuideTypeForModel(MODELS[k]) === want; }) &&
      METER_GUIDE_EVIDENCE.mini99.type === 'center' && METER_GUIDE_EVIDENCE.mini99.confidence === '中' &&
      METER_GUIDE_EVIDENCE.mini99.quote.indexOf('center-weighted meter') >= 0 && METER_GUIDE_EVIDENCE.mini99.url.indexOf('petapixel.com') >= 0 &&
      METER_GUIDE_EVIDENCE.sq6.type === 'global' && METER_GUIDE_EVIDENCE.sq6.confidence === '中' &&
      METER_GUIDE_EVIDENCE.sq6.quote.indexOf('average equivalent of 50% grey') >= 0 && METER_GUIDE_EVIDENCE.sq6.url.indexOf('emulsive.org') >= 0 &&
      !METER_GUIDE_EVIDENCE.sq40 && !METER_GUIDE_EVIDENCE.wide400 && !METER_GUIDE_EVIDENCE.mini90 &&
      typeof METER_GUIDE_OFFICIAL === 'undefined' && !document.querySelector('.mg-line') && !document.querySelector('.mg-circle') && !document.querySelector('.ret .dot') === false);
    t('2.0.61 重新设计的 center 辅助线（mini 99）：三个相机框 on/data-mtype=center，显示「中央 50% 重点圆 + 径向权重光晕 + 权重文字」层，global 层隐藏；标签写中央重点/中心加权；原生收到 center',
      _mgGuides.length === 3 && _mgGuides.every(function(g){ return g.classList.contains('on') && g.getAttribute('data-mtype') === 'center' && getComputedStyle(g).display !== 'none'; }) &&
      _mgGuides.every(function(g){
        var c = g.querySelector('.mg-center'), gl = g.querySelector('.mg-global');
        return !!c && getComputedStyle(c).display !== 'none' && !!gl && getComputedStyle(gl).display === 'none' &&
          !!g.querySelector('.mg-focus') && !!g.querySelector('.mg-glow') && !!g.querySelector('.mg-wt.wc') && !!g.querySelector('.mg-wt.wo') &&
          g.querySelector('.mg-tag').textContent.indexOf('中央重点测光') >= 0 && g.querySelector('.mg-tag').textContent.indexOf('中心加权') >= 0;
      }) &&
      window.__meterGuide === 'center' &&
      $('meterNote').textContent.indexOf('网络评测资料') >= 0 && $('meterNote').textContent.indexOf('中央重点测光') >= 0 &&
      $('meterNote').textContent.indexOf('评测推断') >= 0 && $('meterNote').textContent.indexOf('非官方规格') >= 0);
    t('2.0.61 推荐参数组合模块（#heroMeterSrc）说明当前拍立得机型的测光类型与来源：mini 99 → 中央重点测光（评测推断·可信度中）+ PetaPixel 来源链接 + 评测原文',
      !!$('heroMeterSrc') && $('heroMeterSrc').textContent.indexOf('测光类型') >= 0 && $('heroMeterSrc').textContent.indexOf('中央重点测光') >= 0 &&
      $('heroMeterSrc').textContent.indexOf('可信度中') >= 0 && $('heroMeterSrc').textContent.indexOf('PetaPixel') >= 0 &&
      $('heroMeterSrc').textContent.indexOf('center-weighted meter') >= 0 && $('heroMeterSrc').textContent.indexOf('2024-03-13') >= 0 &&
      !!$('heroMeterSrc').querySelector('a[href*="petapixel.com"]'));
    setModel('sq6'); await sleep(10);
    t('2.0.61 重新设计的 global 辅助线（SQ6）：on/data-mtype=global，显示「整帧虚线边界 + 3×3 等权取样点 + 均匀薄罩」层，center 层隐藏；标签写全局平均/全画面等权；原生收到 global',
      _mgGuides.every(function(g){ return g.classList.contains('on') && g.getAttribute('data-mtype') === 'global' && getComputedStyle(g.display !== undefined ? g.querySelector('.mg-global') : g.querySelector('.mg-global')).display !== 'none' && getComputedStyle(g.querySelector('.mg-center')).display === 'none'; }) &&
      _mgGuides.every(function(g){ return !!g.querySelector('.mg-frame') && !!g.querySelector('.mg-grid') && !!g.querySelector('.mg-veil') && g.querySelector('.mg-tag').textContent.indexOf('全局平均测光') >= 0 && g.querySelector('.mg-tag').textContent.indexOf('全画面等权') >= 0; }) &&
      window.__meterGuide === 'global' && $('meterNote').textContent.indexOf('全局平均测光') >= 0);
    t('2.0.61 #heroMeterSrc 随机型切换：SQ6 → 全局平均测光 + EMULSIVE 来源链接 + 评测原文；不含 mini 99 的来源',
      $('heroMeterSrc').textContent.indexOf('全局平均测光') >= 0 && $('heroMeterSrc').textContent.indexOf('EMULSIVE') >= 0 &&
      $('heroMeterSrc').textContent.indexOf('average equivalent of 50% grey') >= 0 &&
      !!$('heroMeterSrc').querySelector('a[href*="emulsive.org"]') && $('heroMeterSrc').textContent.indexOf('PetaPixel') < 0);
    setModel('mini90'); await sleep(10);
    t('2.0.61 没有依据的机型（mini 90）：不显示任何辅助线——无 on、data-mtype=none、display none、标签清空、原生 none；备注说明未找到能确定测光方式的网络资料',
      _mgGuides.every(function(g){ return !g.classList.contains('on') && g.getAttribute('data-mtype') === 'none' && getComputedStyle(g).display === 'none' && g.querySelector('.mg-tag').textContent === ''; }) &&
      window.__meterGuide === 'none' && $('meterNote').textContent.indexOf('未找到能确定测光方式的网络资料') >= 0 && $('meterNote').textContent.indexOf('不显示测光辅助线') >= 0);
    t('2.0.61 无依据机型（mini 90）的 #heroMeterSrc 明确写「资料不足（未映射）」、按默认测光，不冒充有来源',
      $('heroMeterSrc').textContent.indexOf('资料不足') >= 0 && $('heroMeterSrc').textContent.indexOf('默认测光') >= 0 && !$('heroMeterSrc').querySelector('a'));
    setModel('mini99'); await sleep(10);
    $('showMeterGuide').checked = false; $('showMeterGuide').dispatchEvent(new Event('change')); await sleep(10);
    t('2.0.61 关闭「测光辅助线」：mini 99 也不画（on 移除、display none、原生 none），localStorage=0，备注提示已在设置中关闭',
      localStorage.getItem('mini99_meter_guide') === '0' && _mgGuides.every(function(g){ return !g.classList.contains('on') && getComputedStyle(g).display === 'none'; }) &&
      window.__meterGuide === 'none' && $('meterNote').textContent.indexOf('已在设置中关闭') >= 0);
    $('showMeterGuide').checked = true; $('showMeterGuide').dispatchEvent(new Event('change')); await sleep(10);
    t('2.0.61 再开启「测光辅助线」：恢复 center 辅助线、原生 center、localStorage=1',
      localStorage.getItem('mini99_meter_guide') === '1' && _mgGuides.every(function(g){ return g.classList.contains('on') && g.getAttribute('data-mtype') === 'center' && getComputedStyle(g).display !== 'none'; }) &&
      window.__meterGuide === 'center');
    // ---- 对应测光算法开关 ----
    t('2.0.61 设置里新增「对应测光算法」开关：默认关闭（localStorage 无键），说明写明按当前拍立得机型对应测光算法算推荐参数、没有对应算法的机型仍用默认测光；首页备注默认显示使用默认测光',
      !!$('showMeterAlgo') && $('showMeterAlgo').checked === false && meterAlgoEnabled() === false && !localStorage.getItem('mini99_meter_algo') &&
      $('settingsSheet').textContent.indexOf('对应测光算法') >= 0 && $('settingsSheet').textContent.indexOf('当前拍立得机型') >= 0 &&
      $('settingsSheet').textContent.indexOf('没有对应算法的机型仍用默认测光') >= 0 &&
      $('meterAlgoNote').textContent.indexOf('默认测光') >= 0);
    t('2.0.61 算法核心（线性亮度加权）：center 重点区 65% / 其余 35% 换算 EV 修正——中心亮→测光 EV 上调（更快快门/负补偿压高光）、中心暗→测光 EV 下调（更慢快门/正补偿提亮）；global 整帧等权恒为 0；angle/未知类型/空数据均为 0',
      Math.abs(meterAlgoOffset('center', { full: 0.2, center: 0.6 }) - Math.log2((0.65 * 0.6 + 0.35 * 0.2) / 0.2)) < 1e-9 &&
      Math.abs(meterAlgoOffset('center', { full: 0.6, center: 0.1 }) - Math.log2((0.65 * 0.1 + 0.35 * 0.6) / 0.6)) < 1e-9 &&
      meterAlgoOffset('center', { full: 0.2, center: 0.6 }) > 0 && meterAlgoOffset('center', { full: 0.6, center: 0.1 }) < 0 &&
      meterAlgoOffset('global', { full: 0.2, center: 0.6 }) === 0 && meterAlgoOffset('angle', { full: 0.2, center: 0.6 }) === 0 &&
      meterAlgoOffset('center', null) === 0 && meterAlgoOffset('center', { full: 0, center: 0 }) === 0);
    $('showMeterAlgo').checked = true; $('showMeterAlgo').dispatchEvent(new Event('change')); await sleep(10);
    meterAlgoZone = { full: 0.2, center: 0.6 }; setEV(11); await sleep(10);
    var _dOff = meterAlgoOffset('center', meterAlgoZone), _evC = meterAlgoEffectiveEv(11), _rC = recommend(_evC, curDist());
    t('2.0.61 开启后 mini 99 按中心加权修正 EV 计算推荐参数：effectiveEv = 11 + offset（>11，中心亮→测光 EV 上调→更快快门/负补偿压高光），evVal/快门/补偿/模式/闪光与 recommend(有效EV) 一致，localStorage=1，备注显示中央重点、修正量与 EV',
      localStorage.getItem('mini99_meter_algo') === '1' && meterAlgoEnabled() === true &&
      Math.abs(_evC - Math.max(2, Math.min(16, 11 + _dOff))) < 1e-9 && _evC > 11 + 0.01 &&
      $('evVal').textContent === fmtEv(_evC) && $('shutterVal').textContent === _rC.shutter && $('compVal').textContent === _rC.comp &&
      $('modeVal').textContent === _rC.mode && $('flashVal').textContent === _rC.flash &&
      $('meterAlgoNote').textContent.indexOf('中央重点测光') >= 0 && $('meterAlgoNote').textContent.indexOf('画面加权修正') >= 0 &&
      $('meterAlgoNote').textContent.indexOf('EV ' + fmtEv(_evC)) >= 0);
    $('showMeterAlgo').checked = false; $('showMeterAlgo').dispatchEvent(new Event('change')); await sleep(10);
    setEV(11); await sleep(10);
    t('2.0.61 关闭对应测光算法：mini 99 也回到默认测光 EV（evVal=11.0、推荐=recommend(11)），即使有画面分区数据也不加权；localStorage=0，备注显示默认测光',
      $('showMeterAlgo').checked === false && localStorage.getItem('mini99_meter_algo') === '0' && meterAlgoEnabled() === false &&
      Math.abs(meterAlgoEffectiveEv(11) - 11) < 1e-9 && $('evVal').textContent === '11.0' &&
      $('shutterVal').textContent === recommend(11, curDist()).shutter && $('meterAlgoNote').textContent.indexOf('默认测光') >= 0);
    $('showMeterAlgo').checked = true; $('showMeterAlgo').dispatchEvent(new Event('change')); await sleep(10);
    setModel('mini90'); setEV(11); await sleep(10);
    t('2.0.61 开启算法开关但当前拍立得机型没有对应算法（mini 90）：统一用之前的默认测光——effectiveEv=11、推荐=recommend(11)，备注明确说没有对应算法、沿用默认测光',
      meterAlgoEnabled() === true && meterAlgoEffectiveEv(11) === 11 && $('evVal').textContent === '11.0' &&
      $('shutterVal').textContent === recommend(11, curDist()).shutter &&
      $('meterAlgoNote').textContent.indexOf('没有对应的测光算法') >= 0 && $('meterAlgoNote').textContent.indexOf('默认测光') >= 0);
    setModel('sq6'); setEV(11); await sleep(10);
    t('2.0.61 SQ6 的全局平均算法：整帧等权，修正恒为 0（effectiveEv=11，等同默认整帧平均），备注说明全画面等权/与默认一致；辅助线仍为 global',
      meterAlgoEffectiveEv(11) === 11 && $('evVal').textContent === '11.0' && window.__meterGuide === 'global' &&
      $('meterAlgoNote').textContent.indexOf('全局平均测光') >= 0 && $('meterAlgoNote').textContent.indexOf('全画面等权') >= 0 &&
      $('meterAlgoNote').textContent.indexOf('与默认整帧平均一致') >= 0);
    // 取景画面分区统计：中心亮圆/四周暗 → center>full → 负修正；纯暗画面 → 修正 0
    setModel('mini99'); setEV(11); await sleep(10);
    var _zStatsRes = await (async function(){
      function mk(centerBright){ var c = document.createElement('canvas'); c.width = 48; c.height = 48; var x = c.getContext('2d');
        x.fillStyle = 'rgb(20,20,20)'; x.fillRect(0, 0, 48, 48);
        if(centerBright){ x.fillStyle = 'rgb(230,230,230)'; x.beginPath(); x.arc(24, 24, 8, 0, Math.PI * 2); x.fill(); }
        return c.toDataURL('image/png'); }
      var z1 = await meterAlgoZoneStats(mk(true)), z2 = await meterAlgoZoneStats(mk(false)), z0 = await meterAlgoZoneStats('');
      return { z1: z1, z2: z2, z0: z0 };
    })();
    t('2.0.61 取景画面分区统计 meterAlgoZoneStats：48×48 共 2304 点，中央 50% 直径圆内像素单独平均；中心亮圆/四周暗 → center>full 且 center 算法把测光 EV 上调（正修正）；均匀暗画面 → center≈full、修正≈0；空画面返回 null',
      !!_zStatsRes.z1 && _zStatsRes.z1.px === 2304 && _zStatsRes.z1.cpx > 0 && _zStatsRes.z1.center > _zStatsRes.z1.full &&
      meterAlgoOffset('center', _zStatsRes.z1) > 0.1 &&
      !!_zStatsRes.z2 && Math.abs(_zStatsRes.z2.center - _zStatsRes.z2.full) < 1e-6 &&
      Math.abs(meterAlgoOffset('center', _zStatsRes.z2)) < 1e-9 && _zStatsRes.z0 === null,
      JSON.stringify(_zStatsRes));
    // 端到端：开启算法 + 取景激活（临时把 meterAlgoLive 置真）→ 假桥抓帧 → 分区统计 → 负修正 → 推荐 EV 重算
    var _liveOrig = window.meterAlgoLive; window.meterAlgoLive = function(){ return true; };
    window.__fakeAiFrame = (function(){ var c = document.createElement('canvas'); c.width = 48; c.height = 48; var x = c.getContext('2d');
      x.fillStyle = 'rgb(20,20,20)'; x.fillRect(0, 0, 48, 48);
      x.fillStyle = 'rgb(230,230,230)'; x.beginPath(); x.arc(24, 24, 8, 0, Math.PI * 2); x.fill();
      return c.toDataURL('image/png'); })();
    meterAlgoZone = null; await meterAlgoTick(); await sleep(20);
    var _zTick = meterAlgoZone, _evTick = meterAlgoEffectiveEv(11);
    t('2.0.61 端到端：开启算法且取景激活时抓帧（假桥 captureMeterFrame）→ 分区统计 → 中心亮的画面让 mini 99 的测光 EV 上调（正修正 → 更快快门/负补偿压高光），evVal/推荐随之重算，备注显示修正量与 EV',
      !!_zTick && _zTick.center > _zTick.full && _evTick > 11 && Math.abs(_evTick - (11 + meterAlgoOffset('center', _zTick))) < 1e-9 &&
      $('evVal').textContent === fmtEv(_evTick) && $('meterAlgoNote').textContent.indexOf('画面加权修正') >= 0 &&
      $('meterAlgoNote').textContent.indexOf('EV ' + fmtEv(_evTick)) >= 0);
    window.meterAlgoLive = _liveOrig;
    // ---- 测试清理：算法关、辅助线开、映射不变 ----
    $('showMeterAlgo').checked = false; $('showMeterAlgo').dispatchEvent(new Event('change')); await sleep(10);
    try{ localStorage.removeItem('mini99_meter_algo'); localStorage.removeItem('mini99_meter_guide'); }catch(e){}
    window.__fakeAiFrame = '';
    if(meterAlgoTimer){ clearInterval(meterAlgoTimer); meterAlgoTimer = null; }
    $('showMeterGuide').checked = true; setModel('mini99'); setEV(12); meterAlgoZone = null; applyMeterGuides(); await sleep(10);
    t('2.0.61 测试清理：算法开关默认关、辅助线开关默认开、映射仍为 mini99=center/sq6=global、mini 99 显示 center 辅助线、推荐用默认 EV',
      meterAlgoEnabled() === false && $('showMeterAlgo').checked === false && meterGuideEnabled() === true && $('showMeterGuide').checked === true &&
      JSON.stringify(METER_GUIDE_BY_MODEL) === JSON.stringify({ mini99: 'center', sq6: 'global' }) &&
      window.__meterGuide === 'center' && Math.abs(meterAlgoEffectiveEv(12) - 12) < 1e-9 && !meterAlgoZone);
    // ---- 2.0.62 蒸馏说明书核对：全自动（傻瓜）机型推荐参数组合改为「安全快门」红绿状态 + 可以手持/需要支架 ----
    var _autoKeys = Object.keys(MODELS).filter(function(k){ return isAutoOnlyModel(MODELS[k]); }).sort();
    t('2.0.62 蒸馏说明书核对：全自动/傻瓜机型恰为 9 款（mini11/mini12/mini13/mini40/mini41/SQUARE 2/SQ40/SQ1/WIDE 400）——无曝光补偿（comp:null）、镜头环只决定焦档（focusSetsMode）、闪光只有常亮（不可关）或自动、没有补偿/模式/闪光可选档',
      _autoKeys.join(',') === ['mini11','mini12','mini13','mini40','mini41','square2','sq40','sq1','wide400'].sort().join(',') &&
      _autoKeys.every(function(k){ var M=MODELS[k]; return M.comp === null && M.focusSetsMode === true && !M.flashRules && !M.macroAutoFlash && M.modes.every(function(m){ return M.focus.some(function(z){ return z.mode === m[0]; }); }); }) &&
      _autoKeys.every(function(k){ var fl=MODELS[k].tiers.map(function(x){ return x.flash; }); return fl.every(function(x){ return x === '常闪（不可关）' || x === '自动' || x === '开'; }); }),
      _autoKeys.join(','));
    t('2.0.62 有手动档的 5 款不按傻瓜机处理、保留四格：mini99/mini90/SQ6（补偿+模式+闪光可选）、WIDE 300（Lighten/Darken ±2/3EV + Fill-in 强制闪光）、mini 7+（手动亮度盘/LED 曝光计、固定 1/60s）',
      ['mini99','mini90','sq6','wide300','mini7plus'].every(function(k){ return !isAutoOnlyModel(MODELS[k]); }) &&
      ['mini99','mini90','sq6','wide300'].every(function(k){ return MODELS[k].comp && MODELS[k].comp.length >= 2; }) &&
      MODELS.mini7plus.fixedShutter === 1/60 && MODELS.mini7plus.comp === null && !MODELS.mini7plus.focusSetsMode);
    t('2.0.62 安全快门判定（秒数越小越快）：安全线 1/60s；1/64、1/60、1/100、1/250 为安全（绿/可以手持），1/30、1/13、1/2 为偏慢（红/需要支架）',
      Math.abs(SAFE_SHUTTER_SEC - 1/60) < 1e-12 &&
      safeShutterStatus(1/64).safe === true && safeShutterStatus(1/60).safe === true && safeShutterStatus(1/100).safe === true && safeShutterStatus(1/250).safe === true &&
      safeShutterStatus(1/30).safe === false && safeShutterStatus(1/13).safe === false && safeShutterStatus(1/2).safe === false &&
      safeShutterStatus(1/60).safeSec === SAFE_SHUTTER_SEC);
    // 绿：全自动机型 mini 41 在明亮场景 → 快门够快
    setModel('mini41'); setEV(14); await sleep(10);
    var _r62g = recommend(14, curDist());
    t('2.0.62/2.0.64 全自动机型 mini 41 明亮场景（EV 14）：推荐参数组合隐藏 补偿/焦档/模式/闪光 四格，显示「安全快门」绿色状态——当前快门 '+_r62g.shutter+' 快于 1/60s，徽标「可以手持」（绿色 rgb(52,199,89)），下面推荐「可以手持」，顶部快门也变绿；结论行右侧不再有快门参数（#ssNow/.ssNow 已删除，当前快门只在顶部大字）；四格文本虽隐藏仍同步更新',
      isAutoOnlyModel(curModel()) && getComputedStyle($('manualTiles')).display === 'none' &&
      getComputedStyle($('safeShutter')).display !== 'none' && $('safeShutter').classList.contains('on') && !$('safeShutter').classList.contains('slow') &&
      $('ssBadge').textContent === '可以手持' && !$('ssNow') && $('safeShutter').querySelector('.ssNow') === null && $('shutterVal').textContent === _r62g.shutter &&
      $('ssNote').textContent.indexOf('安全快门 1/60s') >= 0 && $('ssNote').textContent.indexOf('当前快门够快') >= 0 &&
      $('ssAdvice').textContent.indexOf('推荐：可以手持') >= 0 &&
      getComputedStyle($('ssBadge')).color === 'rgb(52, 199, 89)' &&
      $('shutterVal').classList.contains('ss-safe') && !$('shutterVal').classList.contains('ss-slow') && $('evVal').textContent === '14.0' &&
      $('compVal').textContent === _r62g.comp && $('modeVal').textContent === _r62g.mode && $('flashVal').textContent === _r62g.flash,
      'shutter=' + _r62g.shutter + ' badge=' + $('ssBadge').textContent + ' advice=' + $('ssAdvice').textContent + ' color=' + getComputedStyle($('ssBadge')).color);
    // 红：同一机型暗场景 → 快门偏慢
    setEV(8); await sleep(10);
    var _r62r = recommend(8, curDist());
    t('2.0.62/2.0.64 全自动机型 mini 41 暗场景（EV 8）：推荐快门 '+_r62r.shutter+' 慢于 1/60s → 安全快门卡变红（slow），徽标「需要支架」（rgb(255,59,48)），下面推荐「需要支架 / 三脚架」（可放稳在桌面等平面），顶部快门变红并显示当前快门；结论行右侧不再有快门参数（#ssNow 已删除）；四格仍隐藏',
      getComputedStyle($('manualTiles')).display === 'none' && $('safeShutter').classList.contains('on') && $('safeShutter').classList.contains('slow') &&
      $('ssBadge').textContent === '需要支架' && !$('ssNow') && $('shutterVal').textContent === _r62r.shutter &&
      $('ssNote').textContent.indexOf('安全快门 1/60s') >= 0 && $('ssNote').textContent.indexOf('当前快门偏慢') >= 0 &&
      $('ssAdvice').textContent.indexOf('推荐：需要支架 / 三脚架') >= 0 && $('ssAdvice').textContent.indexOf('桌面') >= 0 &&
      getComputedStyle($('ssBadge')).color === 'rgb(255, 59, 48)' &&
      $('shutterVal').classList.contains('ss-slow') && !$('shutterVal').classList.contains('ss-safe'),
      'shutter=' + _r62r.shutter + ' badge=' + $('ssBadge').textContent + ' color=' + getComputedStyle($('ssBadge')).color);
    t('2.0.62/2.0.63/2.0.64 安全快门卡底部有解释（红色/需要支架状态下显示）：说明「安全快门」= 手持还能拍稳的快门底线、实际快门比它快手拿稳就行、比它慢手一抖容易糊；不写“白话：”前缀、只解释概念不重复建议；解释里不再有任何快门参数（无数字、无 1/60 秒 / 1/125s / 1/8s）；红色状态图标 !、建议含“放三脚架…桌面上再拍”',
      !!$('ssExplain') && getComputedStyle($('safeShutter')).display !== 'none' && $('safeShutter').classList.contains('slow') &&
      getComputedStyle($('ssExplain')).display !== 'none' && $('ssExplain').textContent.indexOf('白话') < 0 &&
      $('ssExplain').textContent.indexOf('安全快门就是“手持还能拍稳”的快门底线') === 0 && $('ssExplain').textContent.indexOf('手持还能拍稳') >= 0 &&
      !/[0-9]/.test($('ssExplain').textContent) && $('ssExplain').textContent.indexOf('秒') < 0 &&
      $('ssExplain').textContent.indexOf('实际快门比它快，手拿稳就行；比它慢，手一抖照片就容易糊。') >= 0 &&
      $('ssExplain').textContent.indexOf('支架') < 0 && $('ssExplain').textContent.indexOf('桌面') < 0 &&
      $('ssIcon').textContent === '!' && $('ssAdvice').textContent.indexOf('放三脚架') >= 0 && $('ssAdvice').textContent.indexOf('桌面上再拍') >= 0);
    setEV(14); await sleep(10);
    t('2.0.62/2.0.63 解释段在绿色（可以手持）状态下同样显示、不带“白话”字样；在 #safeShutter 卡片内、位于建议 #ssAdvice 之后；绿色图标 ✓、大字「可以手持」25px、建议小字“正常握稳，直接按快门就行。”',
      getComputedStyle($('safeShutter')).display !== 'none' && !$('safeShutter').classList.contains('slow') && getComputedStyle($('ssExplain')).display !== 'none' &&
      $('ssExplain').textContent.indexOf('白话') < 0 && $('ssExplain').textContent.indexOf('手持还能拍稳') >= 0 && $('safeShutter').contains($('ssExplain')) &&
      $('ssAdvice').compareDocumentPosition($('ssExplain')) & Node.DOCUMENT_POSITION_FOLLOWING &&
      $('ssIcon').textContent === '✓' && $('ssBadge').textContent === '可以手持' && getComputedStyle($('ssBadge')).fontSize === '25px' &&
      getComputedStyle($('ssBadge')).color === 'rgb(52, 199, 89)' && $('ssAdvice').textContent.indexOf('正常握稳，直接按快门就行。') >= 0);
    t('2.0.64 结论卡精简：.ssNow/#ssNow 已从页面与样式中删除（“可以手持 / 需要支架”右侧不再有快门参数）；解释句无任何数字/秒参数，只保留“安全快门就是…快门底线。实际快门比它快，手拿稳就行；比它慢，手一抖照片就容易糊。”；顶部大字快门 #shutterVal 仍显示当前快门',
      !$('ssNow') && !document.querySelector('.ssNow') && $('safeShutter').querySelector('.ssHead').children.length === 2 &&
      $('ssExplain').textContent === '安全快门就是“手持还能拍稳”的快门底线。实际快门比它快，手拿稳就行；比它慢，手一抖照片就容易糊。' &&
      !/[0-9]/.test($('ssExplain').textContent) && $('shutterVal').textContent === _r62g.shutter);
    // ---- 2.0.63 全自动机型 hero 阅读优化：标题标签、flex 重排、测光类型压缩、层级字号 ----
    t('2.0.63 hero 阅读优化（全自动机型）：标题旁显示「全自动 · 按快门就行」标签；.hero 加 autoOnly 并改为纵向 flex 重排，安全快门结论(order 3) 紧跟 EV/快门，排在 小贴士(4)、距离(5)、测光类型(6) 之前',
      document.querySelector('.hero').classList.contains('autoOnly') === true &&
      $('heroTag').textContent === '全自动 · 按快门就行' && getComputedStyle($('heroTag')).display !== 'none' &&
      getComputedStyle(document.querySelector('.hero')).display === 'flex' && getComputedStyle(document.querySelector('.hero')).flexDirection === 'column' &&
      getComputedStyle($('safeShutter')).order === '3' && getComputedStyle($('tipText')).order === '4' &&
      getComputedStyle($('heroGeo')).order === '5' && getComputedStyle($('heroMeterSrc')).order === '6');
    t('2.0.63 全自动机型的测光类型一行压缩：mini 41 显示「测光类型 未确认（资料不足，按默认测光，不画辅助线）」，不再出现“未映射/网络原文/→”等开发向长句，总长 ≤ 30 字',
      $('heroMeterSrc').textContent.indexOf('测光类型') === 0 && $('heroMeterSrc').textContent.indexOf('未确认') >= 0 &&
      $('heroMeterSrc').textContent.indexOf('资料不足') >= 0 && $('heroMeterSrc').textContent.indexOf('默认测光') >= 0 &&
      $('heroMeterSrc').textContent.indexOf('未映射') < 0 && $('heroMeterSrc').textContent.indexOf('网络原文') < 0 && $('heroMeterSrc').textContent.indexOf('→') < 0 &&
      $('heroMeterSrc').textContent.length <= 30);
    t('2.0.63/2.0.64 结论层级：`.ssKicker` 小标题 + `#ssIcon` 圆形图标 + `#ssBadge` 25px 大字 + `#ssNote` 12px 说明 + `#ssAdvice` 14px 建议 + `#ssExplain` 12px 解释；.safeShutter 左侧 4px 状态色条；结论行 `.ssHead` 只剩 图标 + 结论 两个字级节点（没有快门数字）',
      !!document.querySelector('#safeShutter .ssKicker') && document.querySelector('#safeShutter .ssKicker').textContent === '安全快门' &&
      !$('ssNow') && $('safeShutter').querySelector('.ssHead').children.length === 2 &&
      getComputedStyle($('ssNote')).fontSize === '12px' &&
      getComputedStyle($('ssAdvice')).fontSize === '14px' && getComputedStyle($('ssExplain')).fontSize === '12px' &&
      getComputedStyle($('safeShutter')).borderLeftWidth === '4px');
    t('2.0.63 傻瓜机小贴士白话化：mini 41 的 #tipText 不再出现“焦档”，改为“把镜头环拧到对应档位保持距离”（推荐数据 r.tip 原文不变）；近摄警告也改成“把镜头环拧到对应档位并保持合理距离”',
      $('tipText').textContent.indexOf('焦档') < 0 && $('tipText').textContent.indexOf('把镜头环拧到对应档位保持距离') >= 0 &&
      recommend(14, curDist()).tip.indexOf('按所用焦档保持距离') >= 0);
    setDist(0.3); await sleep(10);
    var _hot63 = (lastWarnings || []).filter(function(w){ return w.id === 'subjectHot'; })[0];
    t('2.0.63 傻瓜机近摄警告白话化：0.3m 时 subjectHot 警告出现且不含“焦档”，写“把镜头环拧到对应档位并保持合理距离（微距/自拍 0.3m 以上）”',
      !!_hot63 && _hot63.text.indexOf('焦档') < 0 && _hot63.text.indexOf('把镜头环拧到对应档位并保持合理距离') >= 0);
    setDist(1.2); await sleep(10);
    setEV(8); await sleep(10);
    // 全部 14 款逐一切换核对
    var _ssBad = [];
    for(var _i = 0; _i < _autoKeys.length; _i++){ setModel(_autoKeys[_i]); setEV(14); await sleep(5);
      if(!(getComputedStyle($('manualTiles')).display === 'none' && $('safeShutter').classList.contains('on') && $('ssBadge').textContent === '可以手持')) _ssBad.push(_autoKeys[_i]); }
    var _manualKeys = Object.keys(MODELS).filter(function(k){ return !isAutoOnlyModel(MODELS[k]); });
    for(var _j = 0; _j < _manualKeys.length; _j++){ setModel(_manualKeys[_j]); setEV(12); await sleep(5);
      if(!(getComputedStyle($('manualTiles')).display !== 'none' && !$('safeShutter').classList.contains('on') && getComputedStyle($('safeShutter')).display === 'none' && !$('shutterVal').classList.contains('ss-safe') && !$('shutterVal').classList.contains('ss-slow'))) _ssBad.push(_manualKeys[_j]); }
    t('2.0.62 全部 14 款逐一切换核对：9 款全自动 → 四格隐藏 + 安全快门卡显示（EV 14 明亮 → 可以手持绿色）；5 款有手动档（mini99/mini90/SQ6/wide300/mini7+）→ 四格照常显示（display:grid）+ 安全快门卡隐藏 + 快门不着红绿色',
      _ssBad.length === 0 && _autoKeys.length === 9 && _manualKeys.length === 5, _ssBad.join(','));
    setModel('mini90'); await sleep(10);
    t('2.0.63 手动档机型（mini 90）不受全自动改版影响：.hero 无 autoOnly、#heroTag 隐藏、hero 非 flex 重排、安全快门卡隐藏、四格可见；未映射的测光类型长说明保留（资料不足（未映射）…网络原文）',
      !document.querySelector('.hero').classList.contains('autoOnly') && getComputedStyle($('heroTag')).display === 'none' &&
      getComputedStyle(document.querySelector('.hero')).display !== 'flex' && !$('safeShutter').classList.contains('on') &&
      getComputedStyle($('manualTiles')).display !== 'none' &&
      $('heroMeterSrc').textContent.indexOf('资料不足（未映射）') >= 0 && $('heroMeterSrc').textContent.indexOf('网络原文') >= 0);
    setModel('mini99'); await sleep(10);
    t('2.0.63 手动档机型（mini 99）同样无 autoOnly/标签，切回 mini 99 时全自动阅读改版完全退场',
      !document.querySelector('.hero').classList.contains('autoOnly') && getComputedStyle($('heroTag')).display === 'none' &&
      getComputedStyle(document.querySelector('.hero')).display !== 'flex' && !$('safeShutter').classList.contains('on') &&
      getComputedStyle($('manualTiles')).display !== 'none' && $('compVal').textContent !== '—');
    // WIDE 400：最慢端 1/64s 不慢于 1/60s 安全线 → 仍可手持
    setModel('wide400'); setEV(10.5); await sleep(10);
    var _rW = recommend(10.5, curDist());
    t('2.0.62 WIDE 400 最慢端（EV 10.5，实际快门 1/64s，显示 '+_rW.shutter+'）不慢于 1/60s 安全线 → 仍判可以手持（绿色）；WIDE 400 是 9 款里唯一闪光「自动」而非「常闪（不可关）」，同样不可手动关/强制',
      Math.abs(_rW.shutterSec - 1/64) < 1e-9 && safeShutterStatus(_rW.shutterSec).safe === true && $('ssBadge').textContent === '可以手持' &&
      !$('safeShutter').classList.contains('slow') && MODELS.wide400.tiers.every(function(x){ return x.flash === '自动'; }));
    // 小卡片：全自动机型暗场景安全快门状态 + 正常出图
    setModel('mini41'); setEV(8); await sleep(10);
    var _card62 = await buildParamCard('');
    var _r62c = recommend(8, curDist());
    t('2.0.62 推荐参数小卡片（保存图片）也适配全自动机型：不报错、正常出图（无照片无 AI 时高度仍 2000、宽 1080）；lastCardInfo.safeShutter 记录 safe=false、now=当前快门、label=需要支架；手动档机型该字段为 null',
      !!_card62 && _card62.dataUrl.indexOf('data:image/png') === 0 && _card62.height === 2000 && _card62.width === 1080 &&
      !!lastCardInfo.safeShutter && lastCardInfo.safeShutter.safe === false && lastCardInfo.safeShutter.label === '需要支架' &&
      lastCardInfo.safeShutter.now === _r62c.shutter && lastCardInfo.safeShutter.safeLine === '1/60s',
      JSON.stringify(lastCardInfo.safeShutter) + ' h=' + (_card62 && _card62.height));
    setModel('mini99'); setEV(12); await sleep(10);
    var _card62m = await buildParamCard('');
    t('2.0.62 手动档机型（mini 99）小卡片不写安全快门字段（null），推荐参数组合四格照常显示：补偿/焦档/模式/闪光都有值',
      lastCardInfo.safeShutter === null && !!$('compVal').textContent && $('compVal').textContent !== '—' && getComputedStyle($('manualTiles')).display !== 'none' &&
      !$('safeShutter').classList.contains('on'));
    // 清理：回到默认 mini99 / EV 12 / 算法关 / 辅助线开
    setModel('mini99'); setEV(12); await sleep(10);
    // ---- 2.0.65 个人测光修正拨杆（所有机型；推荐参数组合最右 20 格：上增亮 / 下压暗 / 中间 0）----
    try{ localStorage.removeItem('mini99_trim_v2'); localStorage.removeItem('mini99_trim_v1'); localStorage.removeItem('mini99_trim_step'); localStorage.removeItem('mini99_vision_grade'); }catch(e){}
    setModel('mini99'); setEV(12); updateTrimUI(); await sleep(10);
    var _tlCells = document.querySelectorAll('#tlCells .tlCell');
    t('2.0.65 推荐参数组合最右新增个人修正拨杆：role=slider、可键盘聚焦（tabindex=0）、20 格（上 10 格 pos 增亮 / 下 10 格 neg 压暗）、中间 0 标记；文案标明 ＋亮 / −暗；默认 0 格、0.00 EV、无点亮格；绝对定位在 hero 最右、在 EV 数字右侧',
      !!$('trimLever') && $('trimLever').getAttribute('role') === 'slider' && $('trimLever').getAttribute('tabindex') === '0' &&
      _tlCells.length === 20 && document.querySelectorAll('#tlCells .tlCell.pos').length === 10 && document.querySelectorAll('#tlCells .tlCell.neg').length === 10 &&
      !!document.querySelector('#trimLever .tlZero') && document.querySelector('#trimLever .tlZero').textContent === '0' &&
      $('trimLever').textContent.indexOf('＋亮') >= 0 && $('trimLever').textContent.indexOf('−暗') >= 0 &&
      $('trimLever').getAttribute('aria-valuenow') === '0' && $('tlVal').textContent === '0 格' && $('tlEv').textContent === '0.00 EV' &&
      document.querySelectorAll('#tlCells .tlCell.on').length === 0 &&
      $('trimLever').getAttribute('aria-valuemin') === '-10' && $('trimLever').getAttribute('aria-valuemax') === '10' &&
      getComputedStyle($('trimLever')).position === 'absolute' && getComputedStyle($('trimLever')).display !== 'none' &&
      $('trimLever').getBoundingClientRect().left > $('evVal').getBoundingClientRect().right &&
      $('trimLever').getBoundingClientRect().right <= document.querySelector('.hero').getBoundingClientRect().right,
      JSON.stringify($('trimLever').getBoundingClientRect()) + ' ev=' + JSON.stringify($('evVal').getBoundingClientRect()));
    var _baseR65 = recommend(12, curDist());
    t('2.0.65 默认 0 格时推荐参数不变（不修正）：trimAdjustedEv(12)=12，evVal=12.0，快门/补偿与 recommend(12) 一致；默认精细度 0.10 EV/格、精细度选项 0.05 / 0.10 / 0.20 三档',
      trimStepEv() === 0.1 && trimAdjustedEv(12) === 12 && $('evVal').textContent === '12.0' &&
      $('shutterVal').textContent === _baseR65.shutter && $('compVal').textContent === _baseR65.comp &&
      TRIM_STEPS.join(',') === '0.05,0.1,0.2' && $('trimStepSel').options.length === 3 && $('trimStepSel').value === '0.1');
    // 增亮：+3 格 → +0.30 EV → 推荐 EV 降低 0.3
    var _chg65 = setTrimSteps(3); await sleep(10);
    t('2.0.67 向上拨 3 格（增亮）：拨动只改档位 → 本机档位 +0.30 EV，但有效累计 0 次、无日志（拨动不计数）、tlSum 显示 待确认 · 出结果才计次；推荐 EV = 12 − 0.30 = 11.70（evVal 11.7），推荐参数按 11.7 重算更亮（快门/补偿与 recommend(11.7) 一致、且不同于 recommend(12)）；3 个 pos 格点亮、aria-valuenow=3、显示 +3 格 / +0.30 EV',
      _chg65 === true && Math.abs(trimEvFor(MODELS.mini99) - 0.3) < 1e-9 && trimStateFor(MODELS.mini99).n === 0 &&
      trimStateFor(MODELS.mini99).log.length === 0 && trimPendingFor(MODELS.mini99) === true && Math.abs(trimAdjustedEv(12) - 11.7) < 1e-9 &&
      $('evVal').textContent === '11.7' && $('shutterVal').textContent === recommend(11.7, curDist()).shutter &&
      $('compVal').textContent === recommend(11.7, curDist()).comp &&
      (recommend(11.7, curDist()).shutter !== _baseR65.shutter || recommend(11.7, curDist()).comp !== _baseR65.comp) &&
      document.querySelectorAll('#tlCells .tlCell.on').length === 3 && document.querySelectorAll('#tlCells .tlCell.pos.on').length === 3 &&
      $('trimLever').getAttribute('aria-valuenow') === '3' && $('tlVal').textContent === '+3 格' && $('tlEv').textContent === '+0.30 EV' &&
      $('tlSum').textContent.indexOf('待确认') >= 0 && JSON.parse(localStorage.getItem('mini99_trim_v2'))['mini99|常规'].ev === 0.3,
      'ev=' + $('evVal').textContent + ' shutter=' + $('shutterVal').textContent + ' comp=' + $('compVal').textContent);
    // 压暗：从 +3 拨到 −2 → 累计 −0.20 EV（新位置），记录第 2 次调整、增量 −0.50 EV
    setTrimSteps(-2); await sleep(10);
    t('2.0.67 向下拨到 −2 格（压暗）：档位改到 −0.20 EV，仍不计数（n 仍 0、无日志、待确认）；推荐 EV = 12 + 0.20 = 12.2（evVal 12.2），推荐参数按 12.2 重算更暗；2 个 neg 格点亮、aria-valuenow=−2、显示 −2 格 / −0.20 EV',
      Math.abs(trimEvFor(MODELS.mini99) + 0.2) < 1e-9 && trimStateFor(MODELS.mini99).n === 0 &&
      trimStateFor(MODELS.mini99).log.length === 0 && $('evVal').textContent === '12.2' &&
      $('shutterVal').textContent === recommend(12.2, curDist()).shutter &&
      document.querySelectorAll('#tlCells .tlCell.on').length === 2 && document.querySelectorAll('#tlCells .tlCell.neg.on').length === 2 &&
      $('trimLever').getAttribute('aria-valuenow') === '-2' && $('tlVal').textContent === '−2 格' &&
      $('tlEv').textContent === '−0.20 EV' && $('tlSum').textContent.indexOf('待确认') >= 0,
      'ev=' + $('evVal').textContent + ' tl=' + $('tlVal').textContent + ' ' + $('tlEv').textContent);
    // 所有机型都有拨杆 + 按机型分别累计
    setModel('mini90'); setEV(12); await sleep(10);
    t('2.0.65 所有机型都有拨杆：手动档 mini 90 也显示拨杆（默认 0 格），自己的累计独立（0.00 EV，不动 mini 99 的 −0.20 EV）',
      getComputedStyle($('trimLever')).display !== 'none' && $('trimLever').getAttribute('aria-valuenow') === '0' &&
      Math.abs(trimEvFor(MODELS.mini90)) < 1e-9 && Math.abs(trimEvFor(MODELS.mini99) + 0.2) < 1e-9);
    setTrimSteps(1); await sleep(10);
    t('2.0.65 按机型分别累计：mini 90 拨 +1 格 → mini 90 累计 +0.10 EV（12 → 11.9），mini 99 仍是 −0.20 EV 不受影响；切机型后拨杆位置随机型回显',
      Math.abs(trimEvFor(MODELS.mini90) - 0.1) < 1e-9 && Math.abs(trimEvFor(MODELS.mini99) + 0.2) < 1e-9 &&
      $('evVal').textContent === '11.9' && $('trimLever').getAttribute('aria-valuenow') === '1' &&
      Math.abs(trimAdjustedEv(12) - 11.9) < 1e-9);
    // 键盘：ArrowUp 增亮 1 格 → +0.20 EV → evVal 11.8；ArrowDown 回 +0.10 → 11.9；Home → +10 格(1.00 EV)→11.0；0 键回 0 → 12.0
    $('trimLever').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true })); await sleep(10);
    var _ku = $('evVal').textContent;
    $('trimLever').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true })); await sleep(10);
    var _kd = $('evVal').textContent;
    $('trimLever').dispatchEvent(new KeyboardEvent('keydown', { key: 'Home', bubbles: true })); await sleep(10);
    var _kh = $('evVal').textContent, _khSteps = trimStateFor(MODELS.mini90).ev;
    $('trimLever').dispatchEvent(new KeyboardEvent('keydown', { key: '0', bubbles: true })); await sleep(10);
    t('2.0.67 拨杆键盘可达：ArrowUp 增亮 1 格 → 11.8；ArrowDown 压暗 1 格 → 11.9；Home → 顶格 +10 格（+1.00 EV → 11.0）；按 0 → 回到 0 格（12.0）；每步只是改档位、不计数（有效累计仍 0 次、无日志）',
      _ku === '11.8' && _kd === '11.9' && _kh === '11.0' && Math.abs(_khSteps - 1) < 1e-9 &&
      $('evVal').textContent === '12.0' && $('trimLever').getAttribute('aria-valuenow') === '0' &&
      trimStateFor(MODELS.mini90).n === 0 && trimStateFor(MODELS.mini90).log.length === 0 && Math.abs(trimEvFor(MODELS.mini90)) < 1e-9);
    // 精细度：改 0.05 EV/格 → 存量 ev 不变、拨杆位置按新精细度换算
    setTrimSteps(1); await sleep(10);   /* mini90 → +0.10 EV (1 格 @0.10) */
    $('trimStepSel').value = '0.05'; $('trimStepSel').dispatchEvent(new Event('change')); await sleep(10);
    t('2.0.65 设置「拨杆精细度」：切到 0.05 EV/格后已累计的 EV 不变（mini 90 仍 +0.10 EV、推荐仍 11.9），拨杆位置按新精细度换算成 +2 格，localStorage 记 mini99_trim_step=0.05，当前机型累计说明刷新',
      $('trimStepSel').value === '0.05' && localStorage.getItem('mini99_trim_step') === '0.05' && trimStepEv() === 0.05 &&
      Math.abs(trimEvFor(MODELS.mini90) - 0.1) < 1e-9 && $('evVal').textContent === '11.9' &&
      $('trimLever').getAttribute('aria-valuenow') === '2' && $('trimStateNote').textContent.indexOf('0.05 EV') >= 0 &&
      $('trimStateNote').textContent.indexOf('+0.10 EV') >= 0);
    t('2.0.65 设置里有「拨杆精细度」与本地累计说明：三档 select（细 0.05 / 标准 0.10 / 粗 0.20 EV 每格）、含“本地累计算法修正”“对齐…真实出片”“只存本机、不上传”的说明与清零按钮',
      $('settingsSheet').textContent.indexOf('拨杆精细度') >= 0 && $('settingsSheet').textContent.indexOf('本地累计算法修正') >= 0 &&
      $('settingsSheet').textContent.indexOf('对齐你手头这台相机的真实出片情况') >= 0 && $('settingsSheet').textContent.indexOf('只存本机、不上传') >= 0 &&
      $('settingsSheet').textContent.indexOf('每格 0.05 EV') >= 0 && !!$('trimResetBtn'));
    // 清零当前机型（mini 90），mini 99 不受影响
    $('trimResetBtn').click(); await sleep(10);
    t('2.0.65 「清零当前机型累计」：mini 90 累计归零、拨杆回到 0 格、evVal 回 12.0；mini 99 的累计不受影响（−0.20 EV）',
      Math.abs(trimEvFor(MODELS.mini90)) < 1e-9 && $('trimLever').getAttribute('aria-valuenow') === '0' && $('evVal').textContent === '12.0' &&
      Math.abs(trimEvFor(MODELS.mini99) + 0.2) < 1e-9);
    // 清理：回默认（无累计、0.10 EV/格、mini99 EV12）
    try{ localStorage.removeItem('mini99_trim_v2'); localStorage.removeItem('mini99_trim_v1'); localStorage.removeItem('mini99_trim_step'); localStorage.removeItem('mini99_vision_grade'); }catch(e){}
    $('trimStepSel').value = '0.1';
    setModel('mini99'); setEV(12); updateTrimUI(); await sleep(10);
    t('2.0.65 测试清理：拨杆 0 格 / 0.00 EV、精细度默认 0.10 EV/格、全部机型无累计、evVal 12.0、无点亮格',
      $('trimLever').getAttribute('aria-valuenow') === '0' && trimStepEv() === 0.1 && $('tlEv').textContent === '0.00 EV' &&
      $('evVal').textContent === '12.0' && document.querySelectorAll('#tlCells .tlCell.on').length === 0 &&
      Object.keys(trimAll()).length === 0);
    // ---- 2.0.66 按「机型 × 滤镜」独立累计 + 个人有效视觉修正档位（混合修正）----
    try{ localStorage.removeItem('mini99_trim_v2'); localStorage.removeItem('mini99_trim_v1'); localStorage.removeItem('mini99_vision_grade'); }catch(e){}
    filterSel='常规'; setModel('mini99'); setEV(12); updateTrimUI(); await sleep(10);
    t('2.0.66 设置新增「个人有效视觉修正档位」：全局 −3..+3 七档（每档 0.10 EV）select #visionGradeSel 默认 0；下方有「混合修正」说明（当前机型×当前滤镜拨杆累计 + 个人有效视觉修正档位）',
      !!$('visionGradeSel') && $('visionGradeSel').options.length === 7 && $('visionGradeSel').value === '0' &&
      $('settingsSheet').textContent.indexOf('个人有效视觉修正档位') >= 0 &&
      $('settingsSheet').textContent.indexOf('混合修正') >= 0 &&
      $('settingsSheet').textContent.indexOf('当前「机型 × 当前滤镜」的拨杆累计修正') >= 0 &&
      $('settingsSheet').textContent.indexOf('每档 0.10 EV') >= 0 && visionGrade() === 0);
    t('2.0.66 设置「累计修正明细」（每一项独立清零）与新的按 机型×滤镜 说明：拨杆精细度说明写「当前 机型 × 当前滤镜」；trimItems 默认空提示；trimStateNote 显示 当前项（mini 99 · 常规）',
      $('settingsSheet').textContent.indexOf('累计修正明细') >= 0 && $('settingsSheet').textContent.indexOf('每一项独立清零') >= 0 &&
      $('trimStateNote').textContent.indexOf('当前项（mini 99 · 常规）') >= 0 &&
      $('trimItems').textContent.indexOf('还没有累计') >= 0);
    setTrimSteps(3); await sleep(10);
    var _ti1 = trimAll();
    t('2.0.67 按「机型 × 滤镜」独立累计项（v2）：mini 99 在 常规 拨到 +3 格 → mini99_trim_v2["mini99|常规"].ev=0.3（拨动不计：n=0、无日志、待确认）；明细出现 1 条 + 独立清零按钮；EV = 12 − 0.30 = 11.7',
      _ti1['mini99|常规'].ev === 0.3 && _ti1['mini99|常规'].n === 0 && Math.abs(trimMixedEvFor(MODELS.mini99) - 0.3) < 1e-9 &&
      $('evVal').textContent === '11.7' &&
      $('trimItems').querySelectorAll('.trimItem').length === 1 &&
      !!$('trimItems').querySelector('.trimItemClear') && $('trimStateNote').textContent.indexOf('mini 99 · 常规') >= 0);
    document.querySelector('#filterChips .fchip[data-filter="FG"]').click(); await sleep(10);
    t('2.0.66 切到 FG 滤镜后：累计按 FG 项算（mini99|FG 尚未设置 → 0），混合修正 0、EV 回 12.0；旧 常规 项 0.30 EV 仍在 trimItems 明细中，可独立清零',
      filterSel === 'FG' && Math.abs(trimMixedEvFor(MODELS.mini99)) < 1e-9 && $('evVal').textContent === '12.0' &&
      JSON.parse(localStorage.getItem('mini99_trim_v2'))['mini99|常规'].ev === 0.3 &&
      $('trimItems').querySelectorAll('.trimItem').length === 1);
    setTrimSteps(-2); await sleep(10);
    t('2.0.66 FG 项拨 −2 格 → mini99|FG={ev:−0.2,n:1}；两项独立（常规 0.3 / FG −0.2）；EV 12 → 12.2（evVal 12.2）；明细 2 条',
      JSON.parse(localStorage.getItem('mini99_trim_v2'))['mini99|FG'].ev === -0.2 &&
      JSON.parse(localStorage.getItem('mini99_trim_v2'))['mini99|常规'].ev === 0.3 &&
      $('evVal').textContent === '12.2' && $('trimItems').querySelectorAll('.trimItem').length === 2);
    $('visionGradeSel').value = '2'; $('visionGradeSel').dispatchEvent(new Event('change')); await sleep(10);
    t('2.0.66 个人有效视觉修正档位选 +2（全局，+0.20 EV）：与 FG 项累计 −0.20 EV 混合 = 0 → 测光 EV 回 12.0；明细多出「个人有效视觉修正（全局） +0.20 EV · +2 档」+ 清零；storage mini99_vision_grade=2',
      localStorage.getItem('mini99_vision_grade') === '2' && visionGrade() === 2 && Math.abs(visionEvFor() - 0.2) < 1e-9 &&
      Math.abs(trimMixedEvFor(MODELS.mini99) - 0) < 1e-9 && $('evVal').textContent === '12.0' &&
      $('trimItems').querySelectorAll('.trimItem').length === 3 &&
      $('trimItems').textContent.indexOf('个人有效视觉修正（全局）') >= 0 &&
      $('trimStateNote').textContent.indexOf('视觉档位 +2') >= 0 && $('trimStateNote').textContent.indexOf('混合修正 0.00 EV') >= 0, JSON.stringify({vg: localStorage.getItem('mini99_vision_grade'), vgv: visionGrade(), vEv: visionEvFor(), mixed: trimMixedEvFor(MODELS.mini99), ev: $('evVal').textContent, rows: $('trimItems').querySelectorAll('.trimItem').length, note: $('trimStateNote').textContent}));
    document.querySelector('#filterChips .fchip[data-filter="常规"]').click(); await sleep(10);
    t('2.0.66 混合修正换项只换第一项：切回 常规 后 = 常规累计 +0.30 + 视觉档位 +0.20 = +0.50 EV → 测光 EV 12 → 11.5（evVal 11.5）；FG 项与视觉档位都仍在',
      $('evVal').textContent === '11.5' && Math.abs(trimMixedEvFor(MODELS.mini99) - 0.5) < 1e-9 &&
      JSON.parse(localStorage.getItem('mini99_trim_v2'))['mini99|FG'].ev === -0.2 && visionGrade() === 2);
    var _clearBtn = $('trimItems').querySelector('.trimItemClear[data-tkey="mini99|常规"]');
    _clearBtn.click(); await sleep(10);
    t('2.0.66 点「常规」条的清零：只删 mini99|常规（FG 项与视觉档位 +2 不动）→ 混合 = 0 + 0.2 = +0.20 → EV 11.8；明细剩 2 条',
      !JSON.parse(localStorage.getItem('mini99_trim_v2'))['mini99|常规'] &&
      JSON.parse(localStorage.getItem('mini99_trim_v2'))['mini99|FG'].ev === -0.2 && visionGrade() === 2 &&
      $('evVal').textContent === '11.8' && $('trimItems').querySelectorAll('.trimItem').length === 2);
    $('visionClearBtn').click(); await sleep(10);
    t('2.0.66 点视觉档位的清零：视觉档位回 0（storage 无 mini99_vision_grade）、select 回 0；FG 项 −0.2 仍在明细（明细剩 1 条）；当前选的是 常规（其项已清零）→ 混合 0 → EV 12.0；若切回 FG 则混合 −0.2 → EV 12.2',
      !localStorage.getItem('mini99_vision_grade') && visionGrade() === 0 && $('visionGradeSel').value === '0' &&
      JSON.parse(localStorage.getItem('mini99_trim_v2'))['mini99|FG'].ev === -0.2 &&
      $('evVal').textContent === '12.0' && $('trimItems').querySelectorAll('.trimItem').length === 1, JSON.stringify({vg: localStorage.getItem('mini99_vision_grade'), vgv: visionGrade(), sel: $('visionGradeSel').value, ev: $('evVal').textContent, rows: $('trimItems').querySelectorAll('.trimItem').length, fg: JSON.parse(localStorage.getItem('mini99_trim_v2'))['mini99|FG']}));
    try{ localStorage.removeItem('mini99_trim_v2'); localStorage.removeItem('mini99_trim_v1'); localStorage.removeItem('mini99_vision_grade'); }catch(e){}
    filterSel='常规'; setModel('mini99'); setEV(12); updateTrimUI(); await sleep(10);
    t('2.0.66 测试清理：v2 累计/视觉档位清空、默认 0 格 0.00 EV、evVal 12.0、trimItems 回空提示',
      Object.keys(trimAll()).length === 0 && visionGrade() === 0 && $('evVal').textContent === '12.0' &&
      $('trimItems').textContent.indexOf('还没有累计') >= 0);
    // ---- 2.0.66 个人有效视觉修正档位：中文症状描述 + 数值（小白照症状选） ----
    filterSel='常规'; setModel('mini99'); setEV(12); await sleep(10);
    var _vOpts=[].slice.call($('visionGradeSel').options).map(function(o){ return { v:o.value, t:o.textContent }; });
    t('2.0.66 个人有效视觉修正档位用中文症状描述（value 仍 −3..+3）：−3 高光过曝 / −2 过曝 / −1 整体偏亮 / 0 亮度正常 / +1 整体偏暗 / +2 欠曝 / +3 严重欠曝；每项带数值：−0.30 / −0.20 / −0.10 / 不修正 / +0.10 / +0.20 / +0.30 EV',
      _vOpts.length === 7 && _vOpts[0].v === '-3' && _vOpts[0].t.indexOf('高光过曝') >= 0 && _vOpts[0].t.indexOf('0.30 EV') >= 0 &&
      _vOpts[1].v === '-2' && _vOpts[1].t.indexOf('过曝') >= 0 && _vOpts[1].t.indexOf('0.20 EV') >= 0 &&
      _vOpts[2].v === '-1' && _vOpts[2].t.indexOf('整体偏亮') >= 0 && _vOpts[2].t.indexOf('0.10 EV') >= 0 &&
      _vOpts[3].v === '0' && _vOpts[3].t.indexOf('亮度正常') >= 0 && _vOpts[3].t.indexOf('不修正') >= 0 &&
      _vOpts[4].v === '1' && _vOpts[4].t.indexOf('整体偏暗') >= 0 && _vOpts[4].t.indexOf('0.10 EV') >= 0 &&
      _vOpts[5].v === '2' && _vOpts[5].t.indexOf('欠曝') >= 0 && _vOpts[5].t.indexOf('0.20 EV') >= 0 &&
      _vOpts[6].v === '3' && _vOpts[6].t.indexOf('严重欠曝') >= 0 && _vOpts[6].t.indexOf('0.30 EV') >= 0,
      _vOpts.map(function(o){ return o.v + '=' + o.t.slice(0, 14); }).join(' | '));
    t('2.0.66 档位下有小白色速查 #visionHelp：高光过曝/过曝/整体偏亮/亮度正常/整体偏暗/欠曝/严重欠曝 与档位一一对应；选 −2（过曝）→ 视觉档位 −2、EV 12.2、明细与 trimStateNote 显示“过曝”；visionGradeLabel 映射正确',
      !!$('visionHelp') && $('visionHelp').textContent.indexOf('小白') >= 0 && $('visionHelp').textContent.indexOf('高光过曝') >= 0 &&
      $('visionHelp').textContent.indexOf('整体偏亮') >= 0 && $('visionHelp').textContent.indexOf('严重欠曝') >= 0 &&
      visionGradeLabel(-2) === '过曝' && visionGradeLabel(-3) === '高光过曝' && visionGradeLabel(-1) === '整体偏亮' &&
      visionGradeLabel(0) === '亮度正常' && visionGradeLabel(1) === '整体偏暗' && visionGradeLabel(2) === '欠曝' && visionGradeLabel(3) === '严重欠曝' &&
      (function(){ $('visionGradeSel').value = '-2'; $('visionGradeSel').dispatchEvent(new Event('change')); return true; })() &&
      visionGrade() === -2 && $('evVal').textContent === '12.2' && $('trimStateNote').textContent.indexOf('视觉档位 −2（过曝') >= 0 &&
      $('trimItems').textContent.indexOf('个人有效视觉修正（全局）') >= 0 && $('trimItems').textContent.indexOf('过曝') >= 0,
      $('trimStateNote').textContent);
    // 清理：回到 0 档
    $('visionGradeSel').value = '0'; $('visionGradeSel').dispatchEvent(new Event('change')); await sleep(10);
    t('2.0.66 选回 0 档（亮度正常）：视觉档位清零（storage 无键）、EV 回 12.0、明细无视觉行',
      visionGrade() === 0 && !localStorage.getItem('mini99_vision_grade') && $('evVal').textContent === '12.0' &&
      $('trimItems').textContent.indexOf('个人有效视觉修正（全局）') < 0);
    // ---- 2.0.66 个人有效视觉模块只输出一个数值（档位 → EV）给算法 ----
    t('2.0.66 「个人有效视觉」这个模块只有一个数值输出：选档位 → visionEvFor() 单个 EV（+2 档 → +0.20 EV）；#visionOut 写「个人有效视觉模块输出：+0.20 EV（只此一个数值）· 当前项拨杆累计 0.00 EV → 混合修正 +0.20 EV → 算法」；混合修正 = 拨杆累计 + 这个输出 → trimAdjustedEv = clamp(evBase − mixed)；说明含“个人有效视觉模块只输出一个数值”',
      typeof visionEvFor() === 'number' && Math.abs(visionEvFor()) < 1e-9 &&
      (function(){ $('visionGradeSel').value = '2'; $('visionGradeSel').dispatchEvent(new Event('change')); return true; })() &&
      Math.abs(visionEvFor() - 0.2) < 1e-9 && Math.abs(trimMixedEvFor(MODELS.mini99) - 0.2) < 1e-9 &&
      Math.abs(trimAdjustedEv(12) - 11.8) < 1e-9 && $('evVal').textContent === '11.8' &&
      !!$('visionOut') && $('visionOut').textContent.indexOf('个人有效视觉模块输出：+0.20 EV（只此一个数值）') >= 0 &&
      $('visionOut').textContent.indexOf('当前项拨杆累计 0.00 EV') >= 0 && $('visionOut').textContent.indexOf('→ 混合修正 +0.20 EV → 算法') >= 0 &&
      $('settingsSheet').textContent.indexOf('个人有效视觉模块只输出一个数值') >= 0 && $('settingsSheet').textContent.indexOf('拨杆累计 ＋ 这个输出值 = 混合修正') >= 0,
      $('visionOut') ? $('visionOut').textContent : 'no visionOut');
    $('visionGradeSel').value = '0'; $('visionGradeSel').dispatchEvent(new Event('change')); await sleep(10);
    // ---- 2.0.67 有效累计：拨动不计数，只有一键自动 / 测光给出结果后才记一次 ----
    try{ localStorage.removeItem('mini99_trim_v2'); localStorage.removeItem('mini99_trim_v1'); localStorage.removeItem('mini99_vision_grade'); }catch(e){}
    filterSel='常规'; setModel('mini99'); setEV(12); updateTrimUI(); await sleep(10);
    setTrimSteps(3); await sleep(10);
    var _t67a = trimAll()['mini99|常规'];
    t('2.0.67 拨动拨杆不计数：mini 99 常规 拨到 +3 格 → ev=0.3 但 n=0、log 空、committedEv=0；tlSum 显示「待确认 · 出结果才计次」，trimStateNote/明细含 ⏳待确认；EV 仍按当前档位 11.7（拨杆立即影响推荐）',
      _t67a.ev === 0.3 && _t67a.n === 0 && _t67a.log.length === 0 && _t67a.committedEv === 0 &&
      $('tlSum').textContent === '待确认 · 出结果才计次' &&
      $('trimStateNote').textContent.indexOf('⏳') >= 0 && $('trimItems').textContent.indexOf('⏳') >= 0 &&
      $('evVal').textContent === '11.7' && trimPendingFor(MODELS.mini99) === true);
    var _c67a = commitTrimOnResult('一键自动'); await sleep(10);
    var _t67b = trimAll()['mini99|常规'];
    t('2.0.67 一键自动给出结果后才记一次有效累计：commitTrimOnResult("一键自动") → n=1、log 1 条 {src:"一键自动", d:+0.3, ev:0.3}、committedEv=0.3、pending 清掉；tlSum 回「本地累计 · 1 次」，明细显示 1 次有效累计、无 ⏳',
      _c67a === true && _t67b.n === 1 && _t67b.log.length === 1 && _t67b.log[0].src === '一键自动' &&
      Math.abs(_t67b.log[0].d - 0.3) < 1e-9 && _t67b.committedEv === 0.3 && _t67b.ev === 0.3 &&
      $('tlSum').textContent === '本地累计 · 1 次' && $('trimItems').textContent.indexOf('1 次有效累计') >= 0 &&
      $('trimItems').textContent.indexOf('⏳') < 0 && trimPendingFor(MODELS.mini99) === false);
    t('2.0.67 同一结果重复调用 / 档位没再变 → 不重复计数（幂等）：再 commitTrimOnResult("测光") 返回 false、n 仍 1、log 仍 1 条',
      commitTrimOnResult('测光') === false && trimAll()['mini99|常规'].n === 1 && trimAll()['mini99|常规'].log.length === 1);
    setTrimSteps(1); await sleep(5); setTrimSteps(-1); await sleep(10);
    var _t67c = trimAll()['mini99|常规'];
    t('2.0.67 连续拨两下（+3→+1→−1）在出结果前都只是改档位：n 仍 1、log 仍 1 条、committedEv 仍 0.3、pending=true、ev=−0.1；EV 12.1（按当前档位 −0.1 立即算）',
      _t67c.ev === -0.1 && _t67c.n === 1 && _t67c.log.length === 1 && _t67c.committedEv === 0.3 &&
      trimPendingFor(MODELS.mini99) === true && $('evVal').textContent === '12.1' && $('tlSum').textContent === '待确认 · 出结果才计次');
    var _c67c = commitTrimOnResult('测光'); await sleep(10);
    var _t67d = trimAll()['mini99|常规'];
    t('2.0.67 下一次「测光」给出结果后才再记 1 次：n=2、log 头插 {src:"测光", d:−0.4, ev:−0.1}（旧记录仍在）、committedEv=−0.1、pending 清掉、tlSum 本地累计 · 2 次',
      _c67c === true && _t67d.n === 2 && _t67d.log.length === 2 && _t67d.log[0].src === '测光' &&
      Math.abs(_t67d.log[0].d + 0.4) < 1e-9 && _t67d.log[0].ev === -0.1 && _t67d.committedEv === -0.1 &&
      trimPendingFor(MODELS.mini99) === false && $('tlSum').textContent === '本地累计 · 2 次');
    t('2.0.67 代码接线：finishAutoScan（一键自动出结果）与 startAutoMeter（测光读数：sensor.onreading + 相机定时器）都调用 commitTrimOnResult；setTrimSteps（拨杆/键盘/拖动都走它）里没有 n+1 / log 写入',
      finishAutoScan.toString().indexOf("commitTrimOnResult('一键自动')") >= 0 &&
      startAutoMeter.toString().indexOf("commitTrimOnResult('测光')") >= 0 &&
      startAutoMeter.toString().split("commitTrimOnResult('测光')").length - 1 >= 2 &&
      setTrimSteps.toString().indexOf('Date.now') < 0 && setTrimSteps.toString().indexOf('.n||0)+1') < 0 &&
      setTrimSteps.toString().indexOf('log:') >= 0 && setTrimSteps.toString().indexOf('committedEv:cur.committedEv') >= 0);
    t('2.0.67 设置说明更新：拨杆精细度说明写明「拨杆拨动只改…档位，不计数；只有按下『一键自动』或『测光』并给出推荐结果后，才把当时档位记一次有效累计」；明细说明写明「只有『一键自动 / 测光给出结果』后才记一次，拨动不计数」',
      $('settingsSheet').textContent.indexOf('拨杆拨动只改当前「机型 × 当前滤镜」项的档位，不计数') >= 0 &&
      $('settingsSheet').textContent.indexOf('只有按下「一键自动」或「测光」并给出推荐结果后，才把当时档位记一次有效累计') >= 0 &&
      $('settingsSheet').textContent.indexOf('只有「一键自动 / 测光给出结果」后才记一次，拨动不计数') >= 0);
    // 清理
    try{ localStorage.removeItem('mini99_trim_v2'); localStorage.removeItem('mini99_trim_v1'); localStorage.removeItem('mini99_vision_grade'); }catch(e){}
    $('trimStepSel').value = '0.1'; filterSel='常规'; setModel('mini99'); setEV(12); updateTrimUI(); await sleep(10);
    t('2.0.67 测试清理：v2 累计 / 视觉档位清空、精细度 0.10 EV/格、EV 12.0、拨杆 0 格 0.00 EV、明细回空态',
      Object.keys(trimAll()).length === 0 && visionGrade() === 0 && trimStepEv() === 0.1 &&
      $('evVal').textContent === '12.0' && $('tlEv').textContent === '0.00 EV' &&
      $('trimItems').textContent.indexOf('还没有累计') >= 0);
    // ---- 2.0.68 设置页二级菜单（5 个分类标签）+ 分页阅读 ----
    $('gearBtn').click(); await sleep(30);
    t('2.0.68 设置页新增二级菜单：#setTabs 5 个分类标签（机型·相机 / 测光·修正 / 界面显示 / 外观·开场 / AI 助手），role=tab + aria-selected/aria-controls；5 个 setPane 面板（role=tabpanel）；默认只显示 basic 页（其余 4 页 display:none）',
      !!$('setTabs') && document.querySelectorAll('#setTabs .setTab').length === 5 &&
      ['basic','meter','display','look','ai'].every(function(k){ return !!document.querySelector('#setTabs .setTab[data-setpane="' + k + '"]'); }) &&
      document.querySelector('#setTabs .setTab[data-setpane="basic"]').getAttribute('role') === 'tab' &&
      document.querySelector('#setTabs .setTab[data-setpane="basic"]').getAttribute('aria-selected') === 'true' &&
      document.querySelectorAll('#settingsSheet .setPane').length === 5 &&
      document.querySelector('#settingsSheet .sheetCard').contains($('setTabs')) &&
      $('setPane-basic').classList.contains('on') && !$('setPane-meter').classList.contains('on') &&
      getComputedStyle($('setPane-basic')).display !== 'none' && getComputedStyle($('setPane-meter')).display === 'none' &&
      getComputedStyle($('setPane-display')).display === 'none' && getComputedStyle($('setPane-look')).display === 'none' && getComputedStyle($('setPane-ai')).display === 'none',
      'tab=' + window.__settingsTabName());
    t('2.0.68 分类收纳正确：机型·相机(modelSel/camPermBtn/meterRotSel/meterMirror)；测光·修正(showMeterGuide/showMeterAlgo/trimStepSel/trimStateNote/trimResetBtn/visionGradeSel/visionHelp/visionOut/trimItems)；界面显示(showMeter/showDist/showTimer/showAiBox/showFrameDbg)；外观·开场(scanBgPickBtn/showSplash/showSplashSound/splashPickBtn/scanDur)；AI 助手(aiAuto/aiProvider/aiBase/aiModel/aiKey/aiVision/aiCfgNote)；各 id 唯一',
      ['modelSel','camPermBtn','camPermSysBtn','camPermNote','meterRotSel','meterMirror'].every(function(id){ return $('setPane-basic').contains($(id)); }) &&
      ['showMeterGuide','showMeterAlgo','trimStepSel','trimStateNote','trimResetBtn','visionGradeSel','visionHelp','visionOut','trimItems'].every(function(id){ return $('setPane-meter').contains($(id)); }) &&
      ['showMeter','showDist','showTimer','showAiBox','showFrameDbg'].every(function(id){ return $('setPane-display').contains($(id)); }) &&
      ['scanBgPickBtn','scanBgPickState','showSplash','showSplashSound','splashPickBtn','splashPickState','scanDur'].every(function(id){ return $('setPane-look').contains($(id)); }) &&
      ['aiAuto','aiProvider','aiBase','aiModel','aiKey','aiVision','aiCfgNote','aiFoldBtn'].every(function(id){ return $('setPane-ai').contains($(id)); }) &&
      document.querySelectorAll('#settingsSheet [id="trimStepSel"]').length === 1 && document.querySelectorAll('#settingsSheet [id="modelSel"]').length === 1);
    document.querySelector('#setTabs .setTab[data-setpane="meter"]').click(); await sleep(30);
    t('2.0.68 点「测光 · 修正」标签：只显示这一页（meter on、basic display:none），该 tab aria-selected=true + class on、其它 tab false；sheetCard 滚回顶部；window.__settingsTabName()==="meter"',
      $('setPane-meter').classList.contains('on') && !$('setPane-basic').classList.contains('on') &&
      getComputedStyle($('setPane-meter')).display !== 'none' && getComputedStyle($('setPane-basic')).display === 'none' &&
      document.querySelector('#setTabs .setTab[data-setpane="meter"]').getAttribute('aria-selected') === 'true' &&
      document.querySelector('#setTabs .setTab[data-setpane="basic"]').getAttribute('aria-selected') === 'false' &&
      document.querySelector('#setTabs .setTab[data-setpane="meter"]').classList.contains('on') &&
      document.querySelector('#settingsSheet .sheetCard').scrollTop === 0 && window.__settingsTabName() === 'meter');
    var _tb68 = document.querySelector('#setTabs .setTab[data-setpane="meter"]');
    _tb68.focus(); _tb68.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })); await sleep(20);
    t('2.0.68 标签键盘可达：焦点在「测光 · 修正」时按 → 切到下一个「界面显示」页（active 页与 aria-selected 同步）',
      window.__settingsTabName() === 'display' && $('setPane-display').classList.contains('on') && !$('setPane-meter').classList.contains('on'));
    document.querySelector('#setTabs .setTab[data-setpane="look"]').click(); await sleep(20);
    var _look68 = $('setPane-look').classList.contains('on') && getComputedStyle($('setPane-look')).display !== 'none';
    document.querySelector('#setTabs .setTab[data-setpane="ai"]').click(); await sleep(20);
    t('2.0.68 其它分类同样可切：「外观 · 开场」页有内容；切到「AI 助手」页后只有该页显示（其它 4 页 display:none）',
      _look68 && $('setPane-ai').classList.contains('on') && getComputedStyle($('setPane-ai')).display !== 'none' &&
      ['basic','meter','display','look'].every(function(k){ return getComputedStyle($('setPane-' + k)).display === 'none'; }));
    try{ window.__closeSettings(); }catch(e){} await sleep(260);
    $('gearBtn').click(); await sleep(60);
    t('2.0.68 记住上次分类：关闭设置再打开（gearBtn）仍停在「AI 助手」页（openSheet 恢复 window.__settingsTab）',
      $('settingsSheet').classList.contains('on') && window.__settingsTabName() === 'ai' && $('setPane-ai').classList.contains('on'));
    window.setSettingsTab('basic'); await sleep(20);
    try{ window.__closeSettings(); }catch(e){} await sleep(260);
    t('2.0.68 设置回到默认「机型 · 相机」页后关闭：面板关闭不残留 on/closing，tab 回到 basic',
      window.__settingsTabName() === 'basic' && !$('settingsSheet').classList.contains('on') && !$('settingsSheet').classList.contains('closing'));
    // ---- 2.0.69 主页 + 动效打磨（app-craft） ----
    filterSel='常规'; setModel('mini99'); setEV(12); await sleep(10);
    t('2.0.69 主页数字对齐与文本换行：EV/快门/参数格值 tabular-nums；提示/建议/说明 text-wrap pretty；.row 子项 min-width:0（防溢出）',
      getComputedStyle(document.querySelector('.hero .ev')).fontVariantNumeric.indexOf('tabular-nums') >= 0 &&
      getComputedStyle($('shutterVal')).fontVariantNumeric.indexOf('tabular-nums') >= 0 &&
      getComputedStyle($('tipText')).textWrap === 'pretty' &&
      getComputedStyle(document.querySelector('.row > div')).minWidth === '0px');
    t('2.0.69 主页可点目标与按压反馈：滤镜 chip 最小热区 40px、chip 过渡含 scale 与 background-color（无 transition:all）；AI 主按钮 min-height 44px；#aiResult 出现用 softUp 0.22s',
      getComputedStyle(document.querySelector('#filterChips .chip')).minHeight === '40px' &&
      getComputedStyle(document.querySelector('#filterChips .chip')).transitionProperty.indexOf('scale') >= 0 &&
      getComputedStyle(document.querySelector('#filterChips .chip')).transitionProperty.indexOf('background-color') >= 0 &&
      getComputedStyle($('aiAsk')).minHeight === '44px' &&
      getComputedStyle($('aiResult')).animationName === 'softUp' &&
      near(motionMs(getComputedStyle($('aiResult')).animationDuration), 220, 10));
    // ---- 2.0.70 测光过程对焦音效 + 测光完成震动 ----
    try{ localStorage.removeItem('mini99_focus_sound'); localStorage.removeItem('mini99_meter_vibrate'); }catch(e){}
    t('2.0.70 设置 → 界面显示 新增「对焦音效」「测光完成震动」两个开关（默认开，id=showFocusSound/showMeterVibrate，在 setPane-display 内）；focusSoundOn()/meterVibrateOn() 默认 true',
      !!$('showFocusSound') && !!$('showMeterVibrate') && $('setPane-display').contains($('showFocusSound')) && $('setPane-display').contains($('showMeterVibrate')) &&
      $('showFocusSound').checked && $('showMeterVibrate').checked && focusSoundOn() === true && meterVibrateOn() === true);
    var _fs70 = playFocusSound();
    t('2.0.71 对焦音效改成内嵌采样：FOCUS_SOUND_SRC 为 data:audio/mpeg;base64（SFXMint 机械对焦马达，mp3 41003 B）；playFocusSound() 优先 new Audio(FOCUS_SOUND_SRC).play()、失败退回 playFocusSynth（WebAudio 合成 chirp）；开时返回 true',
      typeof FOCUS_SOUND_SRC === 'string' && FOCUS_SOUND_SRC.indexOf('data:audio/mpeg;base64,') === 0 && FOCUS_SOUND_SRC.length > 50000 &&
      playFocusSound.toString().indexOf('new Audio(FOCUS_SOUND_SRC)') >= 0 && playFocusSound.toString().indexOf('.play()') >= 0 &&
      playFocusSound.toString().indexOf('playFocusSynth()') >= 0 &&
      playFocusSynth.toString().indexOf('createOscillator') >= 0 && playFocusSynth.toString().indexOf('chirp(760,1320') >= 0 && playFocusSynth.toString().indexOf('chirp(1320,1760') >= 0 &&
      _fs70 === true && focusSoundOn() === true);
    var _n70 = window.__calls.length;
    var _v70 = vibrateMeterDone();
    var _vcall = window.__calls.slice(_n70).filter(function(c){ return c.m === 'vibrate'; });
    t('2.0.70 测光完成震动优先原生桥：vibrateMeterDone() → Mini99Native.vibrate(35)（一次，35ms）返回 true',
      _v70 === true && _vcall.length === 1 && _vcall[0].a[0] === 35);
    var _navLog = [];
    try{ Object.defineProperty(navigator, 'vibrate', { value: function(p){ _navLog.push(p); return true; }, configurable: true }); }catch(e){}
    var _savedNative = window.Mini99Native;
    try{ window.Mini99Native = {}; }catch(e){}
    var _v70b = vibrateMeterDone();
    try{ window.Mini99Native = _savedNative; }catch(e){}
    t('2.0.70 没有原生桥时退回 navigator.vibrate(35)：vibrateMeterDone() 调 navigator.vibrate(35) 并返回 true',
      _v70b === true && _navLog.length === 1 && _navLog[0] === 35);
    $('showMeterVibrate').checked = false; $('showMeterVibrate').dispatchEvent(new Event('change')); await sleep(5);
    var _n70c = window.__calls.length;
    var _v70c = vibrateMeterDone();
    t('2.0.70 关掉「测光完成震动」开关：存 mini99_meter_vibrate=0、meterVibrateOn() false、vibrateMeterDone() 返回 false 且不调用原生震动',
      _v70c === false && localStorage.getItem('mini99_meter_vibrate') === '0' && meterVibrateOn() === false &&
      window.__calls.slice(_n70c).filter(function(c){ return c.m === 'vibrate'; }).length === 0);
    $('showMeterVibrate').checked = true; $('showMeterVibrate').dispatchEvent(new Event('change')); await sleep(5);
    $('showFocusSound').checked = false; $('showFocusSound').dispatchEvent(new Event('change')); await sleep(5);
    var _fs70b = playFocusSound();
    t('2.0.70 关掉「对焦音效」开关：存 mini99_focus_sound=0、focusSoundOn() false、playFocusSound() 返回 false',
      _fs70b === false && localStorage.getItem('mini99_focus_sound') === '0' && focusSoundOn() === false);
    $('showFocusSound').checked = true; $('showFocusSound').dispatchEvent(new Event('change')); await sleep(5);
    t('2.0.70 接线检查：startAutoScan / startAutoMeter 开头调 playFocusSound()；finishAutoScan 调 vibrateMeterDone()；startAutoMeter 内 markMeterDone()（首个有效读数，sensor + 相机定时器两处）；原生 onMeterLive 首次有效读数由 __meterVibArmed 触发震动',
      startAutoScan.toString().indexOf('playFocusSound()') >= 0 && startAutoMeter.toString().indexOf('playFocusSound()') >= 0 &&
      finishAutoScan.toString().indexOf('vibrateMeterDone()') >= 0 &&
      startAutoMeter.toString().indexOf('markMeterDone()') >= 0 && startAutoMeter.toString().split('markMeterDone()').length - 1 >= 2 &&
      window.Mini99_onMeterLive.toString().indexOf('__meterVibArmed') >= 0 &&
      window.Mini99_onMeterLive.toString().indexOf('vibrateMeterDone()') >= 0);
    try{ localStorage.removeItem('mini99_focus_sound'); localStorage.removeItem('mini99_meter_vibrate'); }catch(e){}
    t('2.0.70 测试清理：两个设置开关回默认（移除 key、勾选、focusSoundOn/meterVibrateOn true）',
      !localStorage.getItem('mini99_focus_sound') && !localStorage.getItem('mini99_meter_vibrate') &&
      $('showFocusSound').checked && $('showMeterVibrate').checked && focusSoundOn() === true && meterVibrateOn() === true);
    // ---- 2.0.55 一键自动中途手划退出 + 退出即停止 AI 参与 ----
    t('2.0.55 一键自动提示条存在：「滑动屏幕可中途退出」，位于 #autoScan 内、pointer-events:none 不挡触摸',
      !!$('scanSwipeHint') && $('autoScan').contains($('scanSwipeHint')) &&
      $('scanSwipeHint').textContent === '滑动屏幕可中途退出' && getComputedStyle($('scanSwipeHint')).pointerEvents === 'none');
    var _origAiCfg = localStorage.getItem('mini99_ai_cfg');
    aiCfg = aiReadCfg(); aiCfg.auto = true; aiCfg.key = 'sk-test-swipe'; aiCfg.provider = 'glm';
    aiCfg.base = AI_PROVIDERS.glm.base; aiCfg.model = AI_PROVIDERS.glm.model; aiCfg.vision = true;
    aiSaveCfg(); aiSyncInputs();
    t('2.0.55 前置：AI「自动评估」已开启并填 Key', $('aiAuto').checked === true && aiReadCfg().auto === true && aiReadCfg().key === 'sk-test-swipe');
    var _pendingAi = 'pending';
    var _pendingPromise = aiHttpPost('https://example.test/ai', { 'Content-Type': 'application/json' }, '{}').then(function () { _pendingAi = 'resolved'; }, function () { _pendingAi = 'rejected'; });
    await sleep(10);
    t('2.0.55 前置：AI 请求在途（原生代理 aiRequest 已发出、等待回包）',
      _pendingAi === 'pending' && !!window.__lastAi && (window.__aiCalls || 0) > 0);
    $('autoAllSwitch').checked = true; $('autoScan').classList.add('on'); window.__scanSwipeActive = true;
    var _tokBeforeExit = cardAiToken, _sugBeforeLate = JSON.stringify(aiSuggestion);
    window.Mini99_onSwipeExit(); await sleep(20);
    t('2.0.58 原生层手划回调 Mini99_onSwipeExit：退出自动扫描、释放原生 swipe 接管、总开关复位、toast 明确本次测光测距与 AI 评估已中止',
      !$('autoScan').classList.contains('on') && window.__scanSwipeActive === false && !$('autoAllSwitch').checked &&
      $('toast').textContent.indexOf('AI 自动评估已中止') >= 0, $('toast').textContent);
    t('2.0.58 手划退出只中止本次操作，绝不动设置：在途 AI 请求被拒绝/取消、cardAiToken 作废回包；「自动评估」复选框始终勾选、aiCfg.auto 仍 true、localStorage auto 仍 true、标签仍含自动；状态说明本次已中止、设置保持原样',
      _pendingAi === 'rejected' && Object.keys(aiReqWaiters).length === 0 && cardAiToken === _tokBeforeExit + 1 &&
      $('aiAuto').checked === true && aiCfg.auto === true && aiReadCfg().auto === true &&
      JSON.parse(localStorage.getItem('mini99_ai_cfg')).auto === true &&
      ($('aiTag').textContent || '').indexOf('自动') >= 0 &&
      $('aiStatus').textContent.indexOf('本次测光测距与 AI 自动评估已中止') >= 0 &&
      $('aiStatus').textContent.indexOf('设置保持原样') >= 0, $('aiStatus').textContent + ' / checkbox=' + $('aiAuto').checked + ' / tag=' + $('aiTag').textContent);
    var _lateAi = window.__lastAi ? window.__lastAi.id : '';
    if (_lateAi && window.Mini99_onAiResponse) window.Mini99_onAiResponse(_lateAi, 200, '{"advice":"late"}');
    await sleep(15);
    t('2.0.55 退出后原生 AI 迟到回包被忽略（没有等待者，不改建议/不出卡片）',
      Object.keys(aiReqWaiters).length === 0 && JSON.stringify(aiSuggestion) === _sugBeforeLate && _pendingAi === 'rejected');
    // 网页层 pointer 兜底：轻点不退出，下划 90px 退出并同样停止 AI
    aiCfg = aiReadCfg(); aiCfg.auto = true; aiCfg.key = 'sk-test-swipe2'; aiCfg.provider = 'glm';
    aiCfg.base = AI_PROVIDERS.glm.base; aiCfg.model = AI_PROVIDERS.glm.model; aiCfg.vision = true;
    aiSaveCfg(); aiSyncInputs();
    $('autoAllSwitch').checked = true; $('autoScan').classList.add('on'); window.__scanSwipeActive = true;
    var _pe = function (type, x, y, id) { return new PointerEvent(type, { bubbles: true, cancelable: true, pointerId: id || 71, pointerType: 'touch', clientX: x, clientY: y, isPrimary: true }); };
    $('autoScan').dispatchEvent(_pe('pointerdown', 120, 300));
    $('autoScan').dispatchEvent(_pe('pointerup', 126, 306));
    await sleep(10);
    t('2.0.55 轻点/小位移（6px）不会误退出一键自动', $('autoScan').classList.contains('on'));
    $('autoScan').dispatchEvent(_pe('pointerdown', 120, 300, 72));
    $('autoScan').dispatchEvent(_pe('pointerup', 120, 390, 72));
    await sleep(20);
    t('2.0.58 网页层 pointer 兜底：手指下划 90px 退出一键自动，同样只中止本次 AI（界面/内存/存储的自动评估设置都保持开启）、停止原生 swipe 接管',
      !$('autoScan').classList.contains('on') && window.__scanSwipeActive === false &&
      !$('autoAllSwitch').checked && $('aiAuto').checked === true && aiCfg.auto === true && aiReadCfg().auto === true &&
      JSON.parse(localStorage.getItem('mini99_ai_cfg')).auto === true &&
      $('toast').textContent.indexOf('AI 自动评估已中止') >= 0, $('toast').textContent);
    await startAutoScan(); await sleep(10);
    t('2.0.58 下一次一键自动无需恢复设置（设置一直没被改）：aiAuto 仍勾选、aiCfg.auto=true、标签含「自动」，存储 auto 仍 true',
      $('autoScan').classList.contains('on') && $('aiAuto').checked === true && aiCfg.auto === true &&
      aiReadCfg().auto === true && JSON.parse(localStorage.getItem('mini99_ai_cfg')).auto === true &&
      ($('aiTag').textContent || '').indexOf('自动') >= 0, $('aiTag').textContent);
    try{ cancelAutoScan(); }catch(e){}
    await sleep(15);
    t('2.0.58 普通取消一键自动同样不动已保存的 AI 自动评估设置（auto/勾选仍为开）', $('aiAuto').checked === true && aiReadCfg().auto === true);
    $('aiAuto').checked = false; $('aiAuto').dispatchEvent(new Event('change'));
    await startAutoScan(); await sleep(10);
    t('2.0.58 只有用户自己关掉自动评估才影响之后：手动保存 auto=false 后，一键自动开始不会擅自勾回（保持关闭/存储 false）',
      $('aiAuto').checked === false && aiCfg.auto === false && aiReadCfg().auto === false &&
      JSON.parse(localStorage.getItem('mini99_ai_cfg')).auto === false && $('autoScan').classList.contains('on'));
    try{ cancelAutoScan(); }catch(e){}
    await sleep(15);
    setNativeScanSwipe(true);
    t('2.0.55 setNativeScanSwipe(true) 下发原生 setScanSwipeActive(true)', window.__scanSwipeActive === true);
    setNativeScanSwipe(false);
    t('2.0.55 setNativeScanSwipe(false) 释放原生触摸接管', window.__scanSwipeActive === false);
    // 恢复测试前的 AI 配置，避免影响后续回归
    if (_origAiCfg === null) localStorage.removeItem('mini99_ai_cfg'); else localStorage.setItem('mini99_ai_cfg', _origAiCfg);
    aiCfg = aiReadCfg(); aiSyncInputs(); refreshAiTag();
    // ---- 2.0.26 设置迁移：旧 v1=90 → 自动 -1，并写 v2 标记 ----
    var rotSel = $('meterRotSel');
    t('旧取景方向 90 一次性迁移为自动', !!rotSel && rotSel.value === '-1', rotSel ? rotSel.value : 'none');
    t('迁移写入 mini99_meter_rot_v1=-1', localStorage.getItem('mini99_meter_rot_v1') === '-1', localStorage.getItem('mini99_meter_rot_v1'));
    t('迁移标记 mini99_meter_rot_v2=1', localStorage.getItem('mini99_meter_rot_v2') === '1', localStorage.getItem('mini99_meter_rot_v2'));
    t('迁移后方向 -1 下发原生', callsOf('setMeterRotation').some(function (c) { return String(c.a[0]) === '-1'; }));
    // ---- 2.0.15 / 2.0.30 / 2.0.32 已删除的桥不得再被调用 ----
    t('旧桥 setMeterLegacy 未调用', !calls().some(function (c) { return c.m === 'setMeterLegacy'; }));
    t('已删视角桥 setMeterFov 未调用', !calls().some(function (c) { return c.m === 'setMeterFov'; }));
    t('已删机型桥 getDeviceModel 未调用', !calls().some(function (c) { return c.m === 'getDeviceModel'; }));
    t('没有未知桥调用', !calls().some(function (c) { return c.unknown; }),
      calls().filter(function (c) { return c.unknown; }).map(function (c) { return c.m; }).join(','));
    // ---- 2.0.0 机型与初始状态 ----
    var sel = $('modelSel');
    t('默认机型 mini99', sel.value === 'mini99', sel.value);
    t('14 个机型可选', sel.querySelectorAll('option').length === 14, String(sel.querySelectorAll('option').length));
    t('初始 EV 为 12.0', $('evVal').textContent === '12.0', $('evVal').textContent);
    t('标题随机型', document.title.indexOf('instax mini 99') >= 0, document.title);
    // ---- 2.0.27 取景框比例固定不变（不随方向转） ----
    rot(0);
    t('mini 竖拿 46:62', near(ar(), 46 / 62), arStr());
    rot(90);
    t('mini 横拿框仍 46:62', near(ar(), 46 / 62), arStr());
    rot(270);
    t('mini 反向横拿框仍 46:62', near(ar(), 46 / 62), arStr());
    rot(180);
    t('mini 倒拿框仍 46:62', near(ar(), 46 / 62), arStr());
    setModel('square2');
    t('SQUARE 竖拿 1:1', arStr() === '1/1', arStr());
    rot(90);
    t('SQUARE 横拿仍 1:1', arStr() === '1/1', arStr());
    rot(0);
    setModel('wide400');
    t('WIDE 竖拿 62:99（2.0.9 竖拍画幅）', near(ar(), 62 / 99), arStr());
    rot(90);
    t('WIDE 横拿框仍 62:99（2.0.18 固定框）', near(ar(), 62 / 99), arStr());
    rot(180);
    t('WIDE 倒拿框仍 62:99', near(ar(), 62 / 99), arStr());
    setModel('mini99');
    rot(180);
    t('切回 mini 倒拿仍 46:62', near(ar(), 46 / 62), arStr());
    // ---- 2.0.16 / 2.0.20 框尺寸不超视口 ----
    rot(0);
    t('mini 竖拿框比例 46:62', near(boxRatio(), 46 / 62), boxRatio().toFixed(3));
    var w0 = parseFloat($('camwrap').style.width), h0 = parseFloat($('camwrap').style.height);
    t('框不超视口宽', w0 > 0 && w0 <= window.innerWidth - 20, w0 + ' <= ' + window.innerWidth);
    t('框不超视口高', h0 > 0 && h0 <= window.innerHeight, h0 + ' <= ' + window.innerHeight);
    rot(90);
    t('mini 横拿框比例仍 46:62', near(boxRatio(), 46 / 62), boxRatio().toFixed(3));
    rot(0);
    setModel('square2');
    t('SQUARE 框比例 1:1', near(boxRatio(), 1), boxRatio().toFixed(3));
    setModel('wide400');
    rot(90);
    t('WIDE 横拿框比例仍 62:99', near(boxRatio(), 62 / 99), boxRatio().toFixed(3));
    rot(0);
    t('WIDE 竖拿框比例 62:99', near(boxRatio(), 62 / 99), boxRatio().toFixed(3));
    // ---- 2.0.27 设备转向不再下发旋转（画面跟相机一样，不反向抵消） ----
    var rotCalls = callsOf('setMeterRotation').length;
    rot(90); rot(180); rot(270); rot(0);
    t('设备转向不触发 setMeterRotation', callsOf('setMeterRotation').length === rotCalls,
      String(callsOf('setMeterRotation').length - rotCalls));
    // ---- 手动偏移/镜像仍保存并下发 ----
    rotSel.value = '90'; rotSel.dispatchEvent(new Event('change'));
    t('手动偏移 90 保存并下发',
      localStorage.getItem('mini99_meter_rot_v1') === '90' && callsOf('setMeterRotation').slice(-1)[0].a[0] === 90);
    rotSel.value = '-1'; rotSel.dispatchEvent(new Event('change'));
    var mir = $('meterMirror'); mir.checked = true; mir.dispatchEvent(new Event('change'));
    t('取景镜像保存并下发',
      localStorage.getItem('mini99_meter_mirror_v1') === '1' && callsOf('setMeterMirror').slice(-1)[0].a[0] === true);
    mir.checked = false; mir.dispatchEvent(new Event('change'));
    // ---- 1.0.3 设置初始化不再因 $('#'+id) 抛错 ----
    t('开场动画开关初始化', $('showSplash').checked === true);
    t('扫描时长初始化', String($('scanDur').value) === '3.2', $('scanDur').value);
    var sm = $('showMeter'); sm.checked = false; sm.dispatchEvent(new Event('change'));
    t('隐藏测光模块生效并保存', $('secMeter').style.display === 'none' && localStorage.getItem('mini99_mod_showMeter') === '0');
    sm.checked = true; sm.dispatchEvent(new Event('change'));
    t('恢复显示测光模块', $('secMeter').style.display === '');
    // ---- 1.1.4 手动距离控件已删除；1.0.2 滑块锁死问题不可能复现 ----
    t('无 distSlider/distNum 旧控件', !$('distSlider') && !$('distNum'));
    // ---- 2.0.0 参考表 / 快门 / 取景宽 ----
    setModel('mini99'); setEV(12);
    t('mini 99 EV12→1/200s', $('shutterVal').textContent === '1/200s', $('shutterVal').textContent);
    t('mini 99 补偿 5 档', $('refCompBody').querySelectorAll('tr').length === 5, String($('refCompBody').querySelectorAll('tr').length));
    t('mini 99 模式 5 档', $('refModeBody').querySelectorAll('tr').length === 5, String($('refModeBody').querySelectorAll('tr').length));
    t('mini 99 滤镜 6 档', $('refFxBody').querySelectorAll('tr').length === 6, String($('refFxBody').querySelectorAll('tr').length));
    // 2.0.34：按官方拍摄指南核对颜色效果（代号与名称）
    var fxRows = [].slice.call($('refFxBody').querySelectorAll('tr')).map(function (tr) {
      var tds = tr.querySelectorAll('td');
      return [tds[0].textContent, tds[1].textContent];
    });
    t('说明书核对：滤镜代号 FG/WT/LB/SM/SP/LL',
      fxRows.map(function (r) { return r[0]; }).join(',') === 'FG,WT,LB,SM,SP,LL',
      fxRows.map(function (r) { return r[0]; }).join(','));
    t('说明书核对：滤镜名称 绿调/暖调/蓝调/粉调/棕调/漏光',
      fxRows.map(function (r) { return r[1]; }).join(',') === '绿调,暖调,蓝调,粉调,棕调,漏光',
      fxRows.map(function (r) { return r[1]; }).join(','));
    // 2.0.34：曝光补偿 5 档与 EV（说明书规格：−5/3EV、−2/3EV、+2/3EV、+1EV）
    var compRows = [].slice.call($('refCompBody').querySelectorAll('tr')).map(function (tr) {
      var tds = tr.querySelectorAll('td');
      return [tds[0].textContent, tds[1].textContent].join(':');
    });
    t('说明书核对：曝光补偿 L+/L/0/D/D– 与 EV',
      compRows.join(',') === 'L+:+1EV,L:+2/3EV,0:0,D:−2/3EV,D–:−5/3EV', compRows.join(' '));
    // 2.0.34：模式顺序 常规/室内/运动/双重曝光/B 门
    var modeCodes = [].slice.call($('refModeBody').querySelectorAll('tr')).map(function (tr) {
      return tr.querySelector('td').textContent;
    });
    t('说明书核对：模式顺序 常规/室内/运动/双重曝光/B 门',
      modeCodes.join(',') === '常规,室内,运动,双重曝光,B 门', modeCodes.join(','));
    // ================= 2.0.42：按说明书 p19–20 脚注 *5–*8 修正 B 门闪光可用性 =================
    var M99 = curModel(), FR = M99.flashRules;
    t('2.0.42 mini99 闪光可用性表已编码（B门不自动；关闪仅补偿常规）',
      !!FR && FR.noAuto.join(',') === 'B 门' && FR.noOff.join(',') === '室内,运动' && FR.offOnlyNormal.join(',') === '双重曝光,B 门');
    t('2.0.42 闪光可用性边界：B门常规可关；B门 L+/D 不可关；B门不可自动；室内/运动不可关；双重曝光仅常规可关',
      flashAllowed(M99, 'B 门', '0', '关') === true && flashAllowed(M99, 'B 门', '常规', '关') === true &&
      flashAllowed(M99, 'B 门', 'L+', '关') === false && flashAllowed(M99, 'B 门', 'D', '关') === false &&
      flashAllowed(M99, 'B 门', 'L', '自动') === false && flashAllowed(M99, 'B 门', '0', '自动') === false &&
      flashAllowed(M99, '室内', '0', '关') === false && flashAllowed(M99, '运动', '0', '关') === false &&
      flashAllowed(M99, '双重曝光', '0', '关') === true && flashAllowed(M99, '双重曝光', 'D', '关') === false &&
      flashAllowed(M99, '常规', 'D', '关') === true &&
      flashAllowed(M99, 'B 门', 'D', '开') === true && flashAllowed(M99, 'B 门', 'D', '红眼消除') === true);
    setEV(3.9); setDist(1.2);
    $('filterChips').querySelector('[data-filter="常规"]').click();
    var rb0 = recommend(3.9, 1.2);
    t('2.0.42 B门 EV3.9（显示 3.9）常规：补偿 0（不是 B 门）/ 模式 B 门 / 闪光 关；提示补偿须在常规才可关闪',
      rb0.comp === '0' && rb0.compBase === '0' && rb0.mode === 'B 门' && rb0.flash === '关' &&
      rb0.tip.indexOf('按住 B 门最长 10s') >= 0 && rb0.tip.indexOf('不可用定时') >= 0 && rb0.tip.indexOf('不可选自动闪光') >= 0 &&
      rb0.tip.indexOf('常规（•）') >= 0 && rb0.tip.indexOf('强制闪光或红眼消除') >= 0,
      'comp=' + rb0.comp + ' mode=' + rb0.mode + ' flash=' + rb0.flash + ' tip=' + rb0.tip.slice(0, 70));
    $('filterChips').querySelector('[data-filter="WT"]').click();
    var rbw = recommend(3.9, 1.2);
    t('2.0.42 B门 EV3.9 + WT（evBias 0）：仍是 补偿 0 / 闪光 关，不误报冲突',
      rbw.comp === '0' && rbw.compBase === '0' && rbw.mode === 'B 门' && rbw.flash === '关' &&
      rbw.tip.indexOf('无法关闭闪光') < 0 && !rbw.warnings.some(function (w) { return w.id === 'flashRuleForced'; }),
      'comp=' + rbw.comp + ' flash=' + rbw.flash);
    $('filterChips').querySelector('[data-filter="LL"]').click();
    var rbl = recommend(3.9, 1.2);
    t('2.0.42 B门 + LL 把补偿压到 D：自动改推荐「开（强制闪光）」，提示 B门非正常补偿不能关闪',
      rbl.comp === 'D' && rbl.compBase === '0' && rbl.mode === 'B 门' && rbl.flash === '开' &&
      rbl.tip.indexOf('不能关闭闪光') >= 0 && rbl.tip.indexOf('强制闪光') >= 0 && rbl.tip.indexOf('常规（•）') >= 0 &&
      rbl.warnings.some(function (w) { return w.id === 'flashRuleForced'; }),
      'comp=' + rbl.comp + ' flash=' + rbl.flash + ' tip=' + rbl.tip.slice(-70));
    t('2.0.42 页面三格（补偿/模式/闪光）显示的正是可实现的组合',
      $('compVal').textContent === 'D' && $('modeVal').textContent === 'B 门' && $('flashVal').textContent === '开',
      $('compVal').textContent + '/' + $('modeVal').textContent + '/' + $('flashVal').textContent);
    $('filterChips').querySelector('[data-filter="常规"]').click(); setEV(12);
    t('2.0.42 不误伤：常规模式 EV12 / 补偿 0 / 闪光关仍成立', recommend(12, 1.2).flash === '关' &&
      recommend(12, 1.2).mode === '常规' && flashAllowed(curModel(), '常规', '0', '关'));
    var careM99 = $('refCareList').textContent;
    t('2.0.42 说明书注意事项：B 门只有补偿在常规（•）时才可关闪；其他补偿档只可强制闪光/红眼；按 FLASH 默认先强制闪光再红眼',
      careM99.indexOf('B 门只有把曝光补偿放在「常规（•）」时才可设「关闭闪光」') >= 0 &&
      careM99.indexOf('补偿在 D−/D/L/L+ 档时关闭闪光不可用，只能选强制闪光或红眼消除') >= 0 &&
      careM99.indexOf('按 FLASH 时默认先是强制闪光图标，之后只切到红眼消除') >= 0 &&
      careM99.indexOf('室内/运动模式不能关闭闪光') >= 0);
    var m99brief = aiModelBrief(), sysPrompt = aiSystemPrompt();
    t('2.0.42 AI 规格不再写「补偿 B 门」；新增闪光硬约束（B门关闪仅 comp 0，L+/D 只给强制/红眼，室内/运动不可关）',
      m99brief.indexOf('补偿 B 门 / 模式 B 门') < 0 &&
      m99brief.indexOf('【闪光可用性硬约束') >= 0 &&
      m99brief.indexOf('B 门：不可选自动闪光；补偿为常规（0/•）时关闭闪光、强制闪光、红眼消除均可用') >= 0 &&
      m99brief.indexOf('补偿为 D−/D/L/L+ 时关闭闪光不可用，只能选强制闪光或红眼消除') >= 0 &&
      m99brief.indexOf('室内/运动：关闭闪光不可用') >= 0 &&
      sysPrompt.indexOf('B 门想关闭闪光时 comp 必须写「0」') >= 0 &&
      sysPrompt.indexOf('B 门不可给「自动」闪光') >= 0 && sysPrompt.indexOf('模式名填进 comp') >= 0);
    var safe1 = aiRecSafe({ ev: 4, comp: 'B 门', mode: 'B 门', flash: '关', filter: '常规' }, curModel());
    t('2.0.42 AI 安全整理：补偿误填「B 门」→ 按常规 0 处理并加提醒（闪光关仍可成立）',
      safe1.rec.comp === '0' && safe1.rec.flash === '关' && safe1.rec.mode === 'B 门' &&
      safe1.fixes.some(function (s) { return s.indexOf('B 门是拍摄模式，不是补偿档') >= 0; }),
      JSON.stringify(safe1));
    var safe2 = aiRecSafe({ ev: 4, comp: 'L+', mode: 'B 门', flash: '关', filter: '常规' }, curModel());
    t('2.0.42 AI 安全整理：B门 + L+ + 关闪光（不可实现）→ 闪改为开（强制闪光），提醒要关闪须回常规补偿',
      safe2.rec.comp === 'L+' && safe2.rec.flash === '开' &&
      safe2.fixes.some(function (s) { return s.indexOf('不能关闭闪光') >= 0 && s.indexOf('已改为强制闪光') >= 0 && s.indexOf('常规（•）') >= 0; }),
      JSON.stringify(safe2));
    var safe3 = aiRecSafe({ ev: 4, comp: '0', mode: 'B 门', flash: '自动' }, curModel());
    var safe4 = aiRecSafe({ ev: 8, comp: '0', mode: '室内', flash: '关' }, curModel());
    var safe5 = aiRecSafe({ ev: 12, comp: 'D', mode: '常规', flash: '关' }, curModel());
    t('2.0.42 AI 安全整理：B门不可自动→开；室内不可关→开；常规 D 可关不误改',
      safe3.rec.flash === '开' && safe3.fixes.some(function (s) { return s.indexOf('B 门不可选自动闪光') >= 0; }) &&
      safe4.rec.flash === '开' && safe4.fixes.some(function (s) { return s.indexOf('不能关闭闪光') >= 0; }) &&
      safe5.rec.flash === '关' && safe5.rec.comp === 'D' && safe5.fixes.length === 0,
      JSON.stringify([safe3, safe4, safe5]));
    // ================= 2.0.43 全机型说明书组合限制审计：微距/焦档模式/闪光/空档 =================
    function recAt(mk, e, d) { modelKey = mk; filterSel = '常规'; return recommend(e, d); }
    // mini99 自拍/微距档
    var a99 = recAt('mini99', 6, 0.4), a99b = recAt('mini99', 3.9, 0.4), a99std = recAt('mini99', 6, 1.2);
    t('2.0.43 mini99 自拍/微距 0.4m：室内不可用→常规 + L（不是 L+）+ 自动闪光',
      a99.mode === '常规' && a99.comp === 'L' && a99.compBase === 'L' && a99.flash === '自动' && a99.focus.macro === true &&
      a99.tip.indexOf('不能用室内/运动模式') >= 0 && a99.tip.indexOf('L+') >= 0,
      'mode=' + a99.mode + ' comp=' + a99.comp + ' base=' + a99.compBase + ' flash=' + a99.flash);
    t('2.0.43 mini99 微距档 B 门仍可用：补偿 0 / 模式 B 门 / 关闪光',
      a99b.mode === 'B 门' && a99b.comp === '0' && a99b.flash === '关', a99b.mode + '/' + a99b.comp + '/' + a99b.flash);
    t('2.0.43 mini99 标准档 1.2m 仍为室内 + L+ + 开（微距限制不误伤标准档）',
      a99std.mode === '室内' && a99std.comp === 'L+' && a99std.flash === '开', a99std.mode + '/' + a99std.comp + '/' + a99std.flash);
    // mini90 B 门与微距（官方折叠说明书第 2 页表与脚注 *2–*8）
    var m90b = recAt('mini90', 3.9, 1.2), M90 = MODELS.mini90;
    t('2.0.43 mini90 B门：补偿 N / 模式 B门 / 关闪光；默认关闪、不可自动/定时，L+/L/D 需强制闪或红眼',
      m90b.comp === 'N' && m90b.mode === 'B 门' && m90b.flash === '关' &&
      m90b.tip.indexOf('默认关闭闪光') >= 0 && m90b.tip.indexOf('不可用定时') >= 0 &&
      m90b.tip.indexOf('强制闪光或红眼消除') >= 0 && m90b.tip.indexOf('标准（N') >= 0,
      'comp=' + m90b.comp + ' mode=' + m90b.mode + ' flash=' + m90b.flash);
    t('2.0.43 mini90 闪光可用性：派对/儿童不可关；风景可关；B门 N+关可行、L+关不可行、L+开可行、自动不可行',
      !flashAllowed(M90, '派对', 'N', '关') && !flashAllowed(M90, '儿童', 'N', '关') && flashAllowed(M90, '风景', 'N', '关') &&
      flashAllowed(M90, 'B 门', 'N', '关') && !flashAllowed(M90, 'B 门', 'L+', '关') && flashAllowed(M90, 'B 门', 'L+', '开') &&
      !flashAllowed(M90, 'B 门', 'N', '自动') && !flashAllowed(M90, 'Bulb', 'N', '自动'));
    var m90p = recAt('mini90', 6, 1.2), m90m = recAt('mini90', 6, 0.4), m90m2 = recAt('mini90', 8, 0.4);
    t('2.0.43 mini90 标准档 EV6：派对 + L+ + 开 合法', m90p.mode === '派对' && m90p.comp === 'L+' && m90p.flash === '开');
    t('2.0.43 mini90 微距 0.4m：退出派对→标准 + L（L+ 不可用）+ 自动闪光（EV6 与 EV8 两档）',
      m90m.mode === '标准' && m90m.comp === 'L' && m90m.compBase === 'L' && m90m.flash === '自动' && m90m.focus.macro === true &&
      m90m.tip.indexOf('微距档（0.3–0.6m）') >= 0 && m90m.tip.indexOf('L+') >= 0 &&
      m90m2.mode === '标准' && m90m2.comp === 'L' && m90m2.flash === '自动',
      'EV6=' + m90m.mode + '/' + m90m.comp + '/' + m90m.flash + ' EV8=' + m90m2.mode + '/' + m90m2.comp + '/' + m90m2.flash);
    var m90brief = aiModelBrief();
    t('2.0.43 mini90 AI 规格：B门/派对儿童/微距限制与 L+/L/D 需强制闪或红眼 已写入硬约束',
      m90brief.indexOf('【闪光可用性硬约束') >= 0 && m90brief.indexOf('派对/儿童：关闭闪光不可用') >= 0 &&
      m90brief.indexOf('B 门：不可选自动闪光，默认关闭闪光') >= 0 &&
      m90brief.indexOf('曝光补偿为 L/L+/D（非标准 N）时，只有选择强制闪光或红眼消除才可设') >= 0 &&
      m90brief.indexOf('【微距/自拍档硬约束') >= 0 && m90brief.indexOf('微距档（0.3–0.6m）：选它会强制回到标准/默认') >= 0);
    var s90a = aiRecSafe({ ev: 4, comp: 'B 门', mode: 'B 门', flash: '关', distance_m: 1.2 }, M90);
    var s90b = aiRecSafe({ ev: 4, comp: 'L+', mode: 'B 门', flash: '关', distance_m: 1.2 }, M90);
    var s90c = aiRecSafe({ ev: 6, comp: 'L+', mode: '派对', flash: '开', distance_m: 0.4 }, M90);
    t('2.0.43 AI 兜底覆盖 mini90：B门补偿名→N；B门 L+ 关→开；微距档派对/L+→标准/L/自动',
      s90a.rec.comp === 'N' && s90a.rec.flash === '关' && s90a.fixes.some(function (s) { return s.indexOf('标准（N') >= 0; }) &&
      s90b.rec.flash === '开' && s90b.fixes.some(function (s) { return s.indexOf('标准（N') >= 0; }) &&
      s90c.rec.mode === '标准' && s90c.rec.comp === 'L' && s90c.rec.flash === '自动' && s90c.fixes.length >= 2,
      JSON.stringify([s90a, s90b, s90c]).slice(0, 260));
    // SQ6 微距自动闪光 / 非微距常亮（官方 EN 说明书 p12–p16）
    var q1 = recAt('sq6', 6, 1.2), q2 = recAt('sq6', 10, 1.2), q3 = recAt('sq6', 10, 0.4), q4 = recAt('sq6', 6, 0.4), q5 = recAt('sq6', 16, 0.4);
    t('2.0.43 SQ6 闪光随焦档：非微距低/中亮为常亮「开」；微距为「微距」模式+自动；高亮 D 可用抑制键关闪',
      q1.mode === '自动' && q1.flash === '开' && q2.mode === '自动' && q2.flash === '开' &&
      q3.mode === '微距' && q3.flash === '自动' && q4.mode === '微距' && q4.flash === '自动' &&
      q5.mode === '微距' && q5.comp === 'D' && q5.flash === '关' && q3.focus.macro === true,
      [q1, q2, q3, q4, q5].map(function (r) { return r.mode + '/' + r.flash; }).join(' | '));
    var qb = aiModelBrief();
    t('2.0.43 SQ6 AI 规格：微距自动闪光、非微距常亮、闪光抑制键/定时/滤色片说明已注入',
      qb.indexOf('微距模式（0.3–0.5m）：闪光灯为自动电子闪光') >= 0 &&
      qb.indexOf('其他模式且非微距时：闪光灯持续闪光') >= 0 && qb.indexOf('闪光抑制键') >= 0 && qb.indexOf('自拍定时约 10 秒') >= 0);
    var sq6a = aiRecSafe({ ev: 10, comp: '—', mode: '自动', flash: '自动', distance_m: 1.2 }, MODELS.sq6);
    var sq6b = aiRecSafe({ ev: 6, comp: '—', mode: '自动', flash: '开', distance_m: 0.4 }, MODELS.sq6);
    t('2.0.43 AI 兜底覆盖 SQ6：非微距自动→开；微距自动模式开→微距模式+自动闪光',
      sq6a.rec.flash === '开' && sq6a.rec.mode === '自动' && sq6b.rec.mode === '微距' && sq6b.rec.flash === '自动' && sq6b.fixes.length >= 2,
      JSON.stringify([sq6a, sq6b]).slice(0, 220));
    // 镜头焦档=模式的固定焦段机型（mini41/13/12/11/40、SQ40/SQ1、SQUARE 2、WIDE 400/300）
    var links = [['mini41', 12, 0.4, 'CLOSE-UP', '普通'], ['mini13', 12, 0.4, 'CLOSE-UP', '普通'], ['mini12', 12, 0.4, 'CLOSE-UP', '普通'],
      ['mini11', 12, 0.4, '自拍', '普通'], ['mini40', 12, 0.4, '自拍', '普通'], ['sq40', 12, 0.4, '自拍', '标准'], ['sq1', 12, 0.4, '自拍', '标准'],
      ['square2', 12, 0.45, '自拍/微距', '标准']];
    var linksBad = [];
    links.forEach(function (x) { var a = recAt(x[0], x[1], x[2]), b = recAt(x[0], x[1], 1.2); if (a.mode !== x[3] || b.mode !== x[4]) linksBad.push(x[0] + ':' + a.mode + '/' + b.mode); });
    var sq2far = recAt('square2', 12, 5);
    t('2.0.43 镜头焦档=模式：mini41/13/12 CLOSE-UP、mini11/40 自拍、SQ40/SQ1 自拍/标准、SQUARE2 标准/自拍微距/远景，不再显示不存在的自动',
      linksBad.length === 0 && sq2far.mode === '远景', linksBad.join(' | ') + ' far=' + sq2far.mode);
    t('2.0.43 固定常闪机型：mini41/13/12/11/40、SQ40/SQ1、SQUARE2 在微距档仍给常闪（不可关）',
      links.every(function (x) { var r = recAt(x[0], 12, x[2]); return r.flash === '常闪（不可关）'; }));
    var sq2brief = aiModelBrief();
    t('2.0.43 SQUARE 2 AI 规格：模式由焦档决定；硬件色调滤镜冷/暖/关；无补偿/无定时；闪光持续不可关',
      sq2brief.indexOf('【模式由镜头焦档决定') >= 0 && sq2brief.indexOf('冷调') >= 0 && sq2brief.indexOf('暖调') >= 0 &&
      sq2brief.indexOf('无曝光补偿、无自拍定时') >= 0 && sq2brief.indexOf('持续闪光（自动调光）') >= 0);
    var w11 = recAt('mini11', 6, 0.4);
    t('2.0.43 常闪固定机型的近摄警示不再建议做不到的「关闪光」或切慢同步',
      w11.warnings.some(function (w) { return w.id === 'subjectHot'; }) && !w11.warnings.some(function (w) { return w.id === 'bgDark'; }) &&
      w11.warnings.every(function (w) { return w.text.indexOf('切「室内/派对」') < 0 && w.id !== 'subjectHot' || w.text.indexOf('常亮闪光') >= 0; }),
      JSON.stringify(w11.warnings));
    // WIDE 400 / 300 近摄镜与空档（官方中文说明书：近摄镜 40–50cm；普通 0.9–3m；远景 3m 起）
    var w4c = recAt('wide400', 12, 0.45), w4g = recAt('wide400', 12, 0.7), w4n = recAt('wide400', 12, 1.2), w4f = recAt('wide400', 12, 5), w4l = recAt('wide400', 6, 1.2);
    t('2.0.43 WIDE400：0.45m→近摄镜/微距+普通模式；0.7m 空档→模式— + 警告；1.2m→普通；5m→远景；暗处闪光仍为自动',
      w4c.mode === '普通' && w4c.focus.label === '近摄镜/微距' && w4c.flash === '自动' &&
      w4g.focus.invalid === true && w4g.mode === '—' && w4g.focus.label === '距离不适用' &&
      w4g.warnings.some(function (w) { return w.id === 'focusRange'; }) && w4g.tip.indexOf('0.5–0.9m') >= 0 &&
      w4n.mode === '普通' && w4f.mode === '远景' && w4l.mode === '普通' && w4l.flash === '自动',
      [w4c, w4g, w4n, w4f].map(function (r) { return r.mode + '/' + r.focus.label; }).join(' | '));
    var w3c = recAt('wide300', 12, 0.45), w3g = recAt('wide300', 12, 0.7), w3n = recAt('wide300', 12, 1.2), w3f = recAt('wide300', 12, 5), w3l = recAt('wide300', 6, 1.2);
    t('2.0.43 WIDE300：0.45m→近摄镜/微距+普通；0.7m 空档→模式— + 警告；1.2m→普通；5m→远景；暗处 EV6 用强制闪光档',
      w3c.mode === '普通' && w3c.focus.label === '近摄镜/微距' &&
      w3g.focus.invalid === true && w3g.mode === '—' && w3g.warnings.some(function (w) { return w.id === 'focusRange'; }) &&
      w3n.mode === '普通' && w3f.mode === '远景' && w3l.mode === '普通' && w3l.flash === '开',
      [w3c, w3g, w3n, w3f].map(function (r) { return r.mode + '/' + r.flash; }).join(' | '));
    var w3brief = aiModelBrief();
    t('2.0.43 WIDE300 AI 规格：近摄镜 40–50cm/空档/无关闭闪光/无定时/Fill-in 强制闪光已注入',
      w3brief.indexOf('近摄镜可拍 40–50cm') >= 0 && w3brief.indexOf('0.5–0.9m 为空档') >= 0 &&
      w3brief.indexOf('无关闭闪光档') >= 0 && w3brief.indexOf('无自拍定时') >= 0 && w3brief.indexOf('Fill-in') >= 0);
    recAt('wide400', 12, 1.2); var w4brief = aiModelBrief();
    t('2.0.43 WIDE400 AI 规格：近摄镜 40–50cm/空档/无关闭闪光/定时 4-6-8-10 已注入',
      w4brief.indexOf('随附近摄镜可拍 40–50cm') >= 0 && w4brief.indexOf('0.5–0.9m 为空档') >= 0 &&
      w4brief.indexOf('没有关闭闪光档') >= 0 && w4brief.indexOf('4/6/8/10 秒') >= 0);
    // mini 7+：固定对焦 0.6m 起；常闪不可关
    var m7g = recAt('mini7plus', 12, 0.5), m7ok = recAt('mini7plus', 8, 1.2);
    t('2.0.43 mini7+：0.5m 距离不适用+警告；EV8→Hi-Key + 常闪（不可关）；不再写可自动开关闪光',
      m7g.focus.invalid === true && m7g.focus.label === '距离不适用' && m7g.warnings.some(function (w) { return w.id === 'focusRange'; }) &&
      m7g.tip.indexOf('最近对焦 0.6m') >= 0 && m7ok.mode === 'Hi-Key' && m7ok.comp === 'Hi-Key' && m7ok.flash === '常闪（不可关）',
      m7g.focus.label + ' / ' + m7ok.mode + ' / ' + m7ok.flash);
    // 全机型扫掠：模式真实存在、焦档模式一致、闪光规则可设置、补偿合法
    var sweepBad = [], sweepN = 0;
    Object.keys(MODELS).forEach(function (mk) {
      var MM = MODELS[mk];
      [3.0, 5.5, 8.5, 10.5, 12.0, 14.0, 15.5, 16.5].forEach(function (evv) {
        [0.35, 0.45, 0.7, 1.2, 2.5, 4.5].forEach(function (dd) {
          sweepN++; var rr = recAt(mk, evv, dd), M2 = curModel();
          if (M2.flashRules && !flashAllowed(M2, rr.mode, rr.comp, rr.flash)) sweepBad.push(mk + ' ' + evv + ' ' + dd + ' flash ' + rr.mode + '/' + rr.comp + '/' + rr.flash);
          if (rr.mode !== '—' && !M2.modes.some(function (m) { return m[0] === rr.mode; })) sweepBad.push(mk + ' ' + evv + ' ' + dd + ' unknown mode ' + rr.mode);
          if (rr.focus && rr.focus.invalid && rr.mode !== '—' && M2.focusSetsMode) sweepBad.push(mk + ' invalid focus mode ' + rr.mode);
          if (M2.comp && rr.comp !== '—' && rr.comp.indexOf('Hi-Key') < 0 && rr.comp.indexOf('正常') < 0 && !M2.comp.some(function (c) { return c[0] === rr.comp; })) sweepBad.push(mk + ' ' + evv + ' ' + dd + ' bad comp ' + rr.comp);
          if (M2.focusSetsMode && rr.focus && !rr.focus.invalid && rr.focus.mode && rr.mode !== rr.focus.mode) sweepBad.push(mk + ' focus-mode mismatch ' + rr.mode + ' vs ' + rr.focus.mode);
          if (!rr.focus) sweepBad.push(mk + ' no focus');
        });
      });
    });
    t('2.0.43 全机型扫掠（14 机型 × 8 EV × 6 距离 = 672 组合）：模式真实存在、焦档模式一致、闪光规则可设置、补偿合法',
      sweepN === 672 && sweepBad.length === 0, 'n=' + sweepN + ' bad=' + sweepBad.length + ' :: ' + sweepBad.slice(0, 6).join(' | '));
    modelKey = 'mini99'; filterSel = '常规'; setEV(12); setDist(1.2); render();
    setModel('square2'); setEV(12);
    t('SQUARE 2 EV12→1/200s', $('shutterVal').textContent === '1/200s', $('shutterVal').textContent);
    t('SQUARE 2 隐藏补偿节；色调滤镜节显示（关闭/暖调/冷调 3 行）',
      $('refCompSec').style.display === 'none' && $('refFxSec').style.display !== 'none' &&
      $('refFxBody').querySelectorAll('tr').length === 3 && $('refFxHead').textContent.indexOf('色调滤镜') >= 0);
    t('SQUARE 2 模式 3 档', $('refModeBody').querySelectorAll('tr').length === 3, String($('refModeBody').querySelectorAll('tr').length));
    setModel('wide400'); setEV(12);
    t('WIDE 400 EV12→1/160s', $('shutterVal').textContent === '1/160s', $('shutterVal').textContent);
    setModel('mini90'); setEV(12);
    t('mini 90 补偿 4 档', $('refCompBody').querySelectorAll('tr').length === 4, String($('refCompBody').querySelectorAll('tr').length));
    setModel('mini7plus'); setEV(12);
    t('mini 7+ 固定 1/60s', $('shutterVal').textContent === '1/60s', $('shutterVal').textContent);
    // ---- 2.0.35：其余机型官方说明书核对（补偿 EV、模式、注意事项随车型切换） ----
    setModel('mini90'); setEV(12);
    var m90comp = [].slice.call($('refCompBody').querySelectorAll('tr')).map(function (tr) {
      var td = tr.querySelectorAll('td'); return td[0].textContent + ':' + td[1].textContent;
    }).join(',');
    t('mini90 曝光补偿 D/N/L/L+ 与 −2/3EV/+2/3EV/+1EV',
      m90comp === 'D:−2/3EV,N:0,L:+2/3EV,L+:+1EV', m90comp);
    var m90modes = [].slice.call($('refModeBody').querySelectorAll('tr')).map(function (tr) {
      return tr.querySelector('td').textContent;
    }).join(',');
    t('mini90 模式 标准/派对/儿童/风景/双重曝光/B 门',
      m90modes === '标准,派对,儿童,风景,双重曝光,B 门', m90modes);
    t('mini90 注意事项（NP-45A / 0.3–0.6m / 自拍约 10 秒）',
      $('refCareHead').textContent.indexOf('mini 90') >= 0 &&
      $('refCareList').textContent.indexOf('NP-45A') >= 0 &&
      $('refCareList').textContent.indexOf('0.3–0.6m') >= 0 &&
      $('refCareList').textContent.indexOf('自拍定时约 10 秒') >= 0, $('refCareHead').textContent);
    setModel('sq6');
    var sq6comp = [].slice.call($('refCompBody').querySelectorAll('tr')).map(function (tr) {
      var td = tr.querySelectorAll('td'); return td[0].textContent + ':' + td[1].textContent;
    }).join(',');
    t('SQ6 曝光补偿 L/D 为 +2/3EV/−2/3EV', sq6comp === 'L:+2/3EV,D:−2/3EV', sq6comp);
    t('SQ6 注意事项含滤色片/闪光抑制/CR2',
      $('refCareList').textContent.indexOf('滤色片') >= 0 &&
      $('refCareList').textContent.indexOf('闪光抑制') >= 0 &&
      $('refCareList').textContent.indexOf('CR2') >= 0);
    setModel('wide300');
    t('WIDE 300 补偿 ±2/3EV',
      $('refCompBody').textContent.indexOf('+2/3EV') >= 0 && $('refCompBody').textContent.indexOf('−2/3EV') >= 0,
      $('refCompBody').textContent.slice(0, 80));
    t('WIDE 300 注意事项含 Fill-in/强制闪光',
      $('refCareList').textContent.indexOf('Fill-in') >= 0 && $('refCareList').textContent.indexOf('强制闪光') >= 0);
    setModel('wide400'); setEV(12);
    t('WIDE 400 注意事项含 4/6/8/10 秒定时与近摄镜',
      $('refCareList').textContent.indexOf('4 / 6 / 8 / 10 秒') >= 0 &&
      $('refCareList').textContent.indexOf('近摄镜') >= 0);
    t('WIDE 400 亮部推荐不再写“关闪光”', recommend(16, 1.2).flash === '自动', recommend(16, 1.2).flash);
    setModel('square2');
    var sq2rows = [].slice.call($('refModeBody').querySelectorAll('tr')).map(function (tr) {
      return tr.querySelector('td').textContent;
    });
    t('SQUARE 2 自拍/微距档名称对齐',
      sq2rows[0] === '自拍/微距' && $('refCareList').textContent.indexOf('4 节 5 号') >= 0, sq2rows.join(','));
    setModel('mini99');
    t('切回 mini99 恢复原注意事项（10 条）',
      $('refCareList').querySelectorAll('li').length === 10 && $('refCareHead').textContent.indexOf('mini 99') >= 0,
      String($('refCareList').querySelectorAll('li').length));
    setModel('mini99'); rot(0); setDist(1.2);
    t('mini 99 取景宽 1.2m→0.92m', $('frameWidth').textContent.indexOf('0.92m') >= 0, $('frameWidth').textContent);
    setModel('square2'); setDist(1.2);
    t('SQUARE 2 取景宽 1.2m→1.13m', $('frameWidth').textContent.indexOf('1.13m') >= 0, $('frameWidth').textContent);
    setModel('wide400'); rot(0); setDist(1.2);
    t('WIDE 竖拿取景宽 1.2m→0.78m（2.0.9 竖拍）', $('frameWidth').textContent.indexOf('0.78m') >= 0, $('frameWidth').textContent);
    rot(90);
    t('WIDE 横拿取景宽随朝向换边 1.25m（2.0.12）', $('frameWidth').textContent.indexOf('1.25m') >= 0, $('frameWidth').textContent);
    t('WIDE 提示仍 62:99', $('modelHint').textContent.indexOf('取景框 62:99') >= 0, $('modelHint').textContent);
    rot(0);
    setModel('mini90');
    t('机型写入 localStorage', localStorage.getItem('mini99_model_v3') === 'mini90');
    t('modelHint 含 46:62', $('modelHint').textContent.indexOf('取景框 46:62') >= 0, $('modelHint').textContent);
    // 2.0.34：三段对焦（说明书：0.3–0.6 / 0.6–3.0 / 3.0m–∞）与公式复核
    setModel('mini99'); rot(0);
    setDist(0.4);
    t('说明书核对：微距/自拍档 0.3–0.6m', $('focusRange').textContent === '0.3–0.6m', $('focusRange').textContent);
    setDist(1.2);
    t('说明书核对：标准档 0.6–3.0m', $('focusRange').textContent === '0.6–3.0m', $('focusRange').textContent);
    setDist(5);
    t('说明书核对：风景档 3.0m–∞', $('focusRange').textContent === '3.0m–∞', $('focusRange').textContent);
    setDist(1.2);
    // 组合公式复核：t = N²·100/(ISO·2^EV)，N=12.7 ISO=800 → C=20.16；EV7→0.1575s≈1/6s，EV9→0.0394s≈1/25s
    setEV(7);
    t('公式复核：EV7 → 1/6s', $('shutterVal').textContent === '1/6s', $('shutterVal').textContent);
    setEV(9);
    t('公式复核：EV9 → 1/25s', $('shutterVal').textContent === '1/25s', $('shutterVal').textContent);
    setEV(12);
    // 2.0.34：说明书注意事项节与倒计时说明
    t('注意事项节存在（≥ 10 条）',
      !!$('refCareSec') && !!$('refCareList') && $('refCareList').querySelectorAll('li').length >= 10,
      $('refCareList') ? String($('refCareList').querySelectorAll('li').length) : 'none');
    var careText = $('refCareList') ? $('refCareList').textContent : '';
    [
      ['显影约 90 秒', '显影约 90 秒'],
      ['闪光范围 0.3–2.7m', '0.3–2.7m'],
      ['B 门最长 10 秒', '最长 10 秒'],
      ['红眼消除预闪 3 次', '预闪 3 次'],
      ['按快门后停留 2–3 秒', '停留 2–3 秒'],
      ['晕影勿触叶片', '勿触摸镜头内部叶片'],
      ['樟脑丸', '樟脑丸'],
      ['X 光', 'X 光'],
      ['NP-70S', 'NP-70S'],
      ['使用温度 +5°C～+40°C', '+5°C～+40°C'],
      ['5 分钟自动关机', '5 分钟自动关机'],
      ['B 门不能定时', '不能用定时拍摄'],
      ['相纸 86×54mm / 画面 62×46mm', '86×54mm，画面 62×46mm'],
      ['自动测光 LV 5.0–14.8', 'LV 5.0–14.8'],
      ['漏光 5 种随机', '漏光为 5 种随机效果'],
    ].forEach(function (kv) {
      t('注意事项含 ' + kv[0], careText.indexOf(kv[1]) >= 0 || document.body.textContent.indexOf(kv[1]) >= 0);
    });
    var timerText = $('secTimer').textContent;
    t('倒计时说明含 10 秒/7 秒/3 秒/6.5 秒/B 门不可定时',
      timerText.indexOf('约 10 秒') >= 0 && timerText.indexOf('7 秒') >= 0 &&
      timerText.indexOf('3 秒') >= 0 && timerText.indexOf('6.5 秒') >= 0 &&
      timerText.indexOf('B 门模式不可用定时拍摄') >= 0);
    setModel('mini99');
    // ---- 1.0.7 模式切页 ----
    [].slice.call(document.querySelectorAll('#segMode button')).filter(function (b) { return b.dataset.mode === 'ev'; })[0].click();
    t('EV 模式切页', !$('evWrap').classList.contains('hide') && $('luxWrap').classList.contains('hide'));
    [].slice.call(document.querySelectorAll('#segMode button')).filter(function (b) { return b.dataset.mode === 'lux'; })[0].click();
    // ---- 1.0.7 / 2.0.12 原生测距回传与坐标只乘一次 DPR ----
    var distSw = $('distSwitch');
    distSw.checked = true; distSw.dispatchEvent(new Event('change'));
    t('原生测距打开调用 showMeter', callsOf('showMeter').length >= 1, String(callsOf('showMeter').length));
    t('测距框显示且状态行保留 distTag', $('camwrap').classList.contains('on') && !!$('camstatus').querySelector('#distTag'));
    var camwrap = $('camwrap');
    camwrap.scrollIntoView({ block: 'center' });
    await frame();
    var rr = camwrap.getBoundingClientRect();
    var ups = callsOf('updateMeterRect');
    var u = ups.length ? ups[ups.length - 1].a : null;
    t('坐标只乘一次 DPR（CSS px × 2）',
      !!u && near(u[0], rr.left * 2, 2) && near(u[1], Math.max(0, rr.top) * 2, 2) && near(u[2], rr.width * 2, 2),
      JSON.stringify({ u: u, rect: [rr.left, rr.top, rr.width, rr.bottom], iw: window.innerWidth, ih: window.innerHeight }));
    // ---- 1.1.5 滚出视口隐藏但不断相机 ----
    var hideBefore = callsOf('hideMeter').length;
    var origRect = camwrap.getBoundingClientRect;
    camwrap.getBoundingClientRect = function () {
      return { left: 0, top: -1000, right: 100, bottom: -900, width: 100, height: 100 };
    };
    window.dispatchEvent(new Event('scroll'));
    var visCalls = callsOf('setMeterVisible');
    t('滚出视口 setMeterVisible(false)', visCalls.length > 0 && visCalls[visCalls.length - 1].a[0] === false);
    t('滚出视口不调用 hideMeter（不断相机）', callsOf('hideMeter').length === hideBefore);
    camwrap.getBoundingClientRect = origRect;
    window.dispatchEvent(new Event('scroll'));
    visCalls = callsOf('setMeterVisible');
    t('滚回视口 setMeterVisible(true)', visCalls[visCalls.length - 1].a[0] === true);
    // ---- 原生实时回传：同帧合批、只渲染一次；EV/距离写入界面 ----
    var autoSw = $('autoSwitch'); autoSw.checked = true; autoSw.dispatchEvent(new Event('change'));
    var renders = 0, origRender = window.render;
    window.render = function () { renders++; return origRender.apply(this, arguments); };
    for (var i = 0; i < 10; i++) { window.Mini99_onMeterLive(1.5, 13.5); }
    t('同帧 10 次回传不立即重绘（合批）', renders === 0, String(renders));
    await frame();
    t('同帧 10 次回传只重绘 1 次', renders === 1, String(renders));
    window.render = origRender;
    t('原生 EV/距离写入界面',
      $('evVal').textContent === '13.5' && $('meterEV').textContent === '13.5' &&
      $('fdVal').textContent === '1.50' && $('heroGeo').textContent.indexOf('1.5 m') >= 0,
      [$('evVal').textContent, $('meterEV').textContent, $('fdVal').textContent, $('heroGeo').textContent].join(' | '));
    // ---- 1.0.8 / 1.0.9 原生错误回传 ----
    var hide2 = callsOf('hideMeter').length;
    window.Mini99_onMeterError('selftest-boom');
    t('原生错误写入状态行',
      $('camstatus').textContent.indexOf('原生相机出错') >= 0 && $('camstatus').textContent.indexOf('selftest-boom') >= 0,
      $('camstatus').textContent);
    t('原生错误 toast', $('toast').classList.contains('show') && $('toast').textContent === '原生相机出错');
    t('原生错误后 hideMeter', callsOf('hideMeter').length === hide2 + 1);
    t('状态行重建后 #fdVal/#distTag 仍在', !!$('fdVal') && !!$('distTag'));
    autoSw.checked = false; autoSw.dispatchEvent(new Event('change'));
    distSw.checked = false; distSw.dispatchEvent(new Event('change'));
    t('关闭自动测距/测光后复位', !autoSw.checked && !distSw.checked);
    // ---- 1.0.8 上次闪退堆栈 ----
    window.Mini99_onCrash('堆栈X');
    var crashBox = [].slice.call(document.querySelectorAll('body > div')).filter(function (d) {
      return d.textContent.indexOf('上次闪退的堆栈') >= 0;
    })[0];
    t('崩溃堆栈可显示', !!crashBox && crashBox.textContent.indexOf('堆栈X') >= 0);
    if (crashBox) { crashBox.onclick(); t('崩溃堆栈点击关闭', !document.body.contains(crashBox)); }
    // ---- 页面错误条（排障用） ----
    window.dispatchEvent(new ErrorEvent('error', { message: 'selftest-boom' }));
    var eb = $('__errbox');
    t('脚本错误条出现', !!eb && eb.textContent.indexOf('selftest-boom') >= 0);
    if (eb) eb.onclick();
    if (window.__errors.length && window.__errors[window.__errors.length - 1] === 'selftest-boom') {
      window.__errors.pop();
    }
    // ================= 2.0.36：滤镜经验（FILTERS）+ 手动滤镜选择 =================
    setModel('mini99'); rot(0); setDist(1.2); setEV(12);
    var fbox = $('filterChips');
    t('2.0.36 mini99 显示滤镜行，7 个 chip',
      !!$('filterRow') && $('filterRow').style.display !== 'none' && fbox.querySelectorAll('button').length === 7,
      String(fbox.querySelectorAll('button').length));
    t('2.0.36 初始滤镜为常规且选中',
      filterSel === '常规' && fbox.querySelector('[data-filter="常规"]').classList.contains('on'));
    t('2.0.36 常规推荐补偿仍为 0（旧行为不变）', recommend(12, 1.2).comp === '0', recommend(12, 1.2).comp);
    fbox.querySelector('[data-filter="FG"]').click();
    t('2.0.36 选 FG 后补偿 0→D（evBias −1）', recommend(12, 1.2).comp === 'D', recommend(12, 1.2).comp);
    t('2.0.36 FG 的 tip 含滤镜名与经验', recommend(12, 1.2).tip.indexOf('FG') >= 0 && recommend(12, 1.2).tip.indexOf('绿调') >= 0);
    t('2.0.36 FG 返回 filter/filterName/filterBias 字段',
      recommend(12, 1.2).filter === 'FG' && recommend(12, 1.2).filterName === '绿调' && recommend(12, 1.2).filterBias === -1);
    t('2.0.36 FG 追加稳定 id 的警示', recommend(12, 1.2).warnings.some(function (w) { return w.id === 'filter_FG'; }));
    t('2.0.36 filterAdvice 显示 FG 与补偿 D',
      $('filterAdvice').textContent.indexOf('FG') >= 0 && $('filterAdvice').textContent.indexOf('D') >= 0,
      $('filterAdvice').textContent.slice(0, 80));
    t('2.0.36 FG chip 选中', fbox.querySelector('[data-filter="FG"]').classList.contains('on'));
    t('2.0.36 滤镜选择不写 localStorage',
      localStorage.getItem('mini99_filter') === null &&
      !Object.keys(localStorage).some(function (k) { return k.indexOf('filter') >= 0; }),
      Object.keys(localStorage).join(','));
    fbox.querySelector('[data-filter="常规"]').click();
    t('2.0.36 点回常规恢复补偿 0', recommend(12, 1.2).comp === '0' && filterSel === '常规');
    // 场景快选不应清掉滤镜 chip 的选中态
    fbox.querySelector('[data-filter="LB"]').click();
    var sc0 = document.querySelectorAll('#sceneChips .chip')[0];
    sc0.click();
    t('2.0.36 点场景快选后滤镜选中态保留', filterSel === 'LB' && fbox.querySelector('[data-filter="LB"]').classList.contains('on'));
    fbox.querySelector('[data-filter="常规"]').click(); setEV(12);
    setModel('mini12');
    t('2.0.36 没有可手动选滤镜的机型（mini 12）隐藏滤镜行', $('filterRow').style.display === 'none');
    setModel('mini99');
    t('2.0.36 切回 mini99 滤镜仍为常规', filterSel === '常规' && fbox.querySelector('[data-filter="常规"]').classList.contains('on'));
    fbox.querySelector('[data-filter="FG"]').click();
    setModel('sq6'); setModel('mini99');
    t('2.0.36 切机型后滤镜重置为常规', filterSel === '常规' && recommend(12, 1.2).comp === '0');
    // ================= 2.0.50 多机型滤镜：mini 99 LED / SQ6 闪光灯滤色片 / SQUARE 2 镜头前色调滤镜 =================
    var fxModels = Object.keys(MODELS).filter(function (k) { return !!MODELS[k].effects; }).sort();
    t('2.0.50 能手动选滤镜的机型 = mini99 / SQ6 / SQUARE 2（不再只有 mini 99），其余 11 款无滤镜',
      fxModels.join(',') === 'mini99,sq6,square2' && !MODELS.mini12.effects && !MODELS.wide400.effects, fxModels.join(','));
    t('2.0.50 各滤镜机制已标注：mini99=led、sq6=flash、square2=tint，且 evBias 只有 mini99 的 LED 可为负',
      MODELS.mini99.filterKind === 'led' && MODELS.sq6.filterKind === 'flash' && MODELS.square2.filterKind === 'tint' &&
      MODELS.sq6.effects.every(function (e) { return FILTERS[e[0]].evBias === 0 && FILTERS[e[0]].kind === 'flash'; }) &&
      MODELS.square2.effects.every(function (e) { return FILTERS[e[0]].evBias === 0 && FILTERS[e[0]].kind === 'tint'; }));
    setModel('square2'); filterSel = '常规'; setEV(12); setDist(1.2); render();
    var fbox2 = $('filterChips');
    var labels2 = [].map.call(fbox2.querySelectorAll('button'), function (b) { return b.textContent; }).join(',');
    t('2.0.50 SQUARE 2 显示滤镜行：关闭/暖调/冷调 3 个 chip（代号不暴露给用户），说明行随机型更新',
      $('filterRow').style.display !== 'none' && labels2 === '关闭,暖调,冷调' && filterSel === '常规' &&
      $('filterAdvice').textContent.indexOf('滤镜 关闭') === 0 && $('filterLabelText').textContent.indexOf('色调滤镜') >= 0,
      labels2 + ' | ' + $('filterLabelText').textContent);
    var sq2base = recommend(12, 1.2);
    fbox2.querySelector('[data-filter="S2W"]').click();
    var sq2w = recommend(12, 1.2);
    t('2.0.50 SQUARE 2 暖调参与推荐结果：filter=S2W/filterName=暖调/evBias=0，补偿仍为 — 不变，tip 带暖调说明',
      sq2w.filter === 'S2W' && sq2w.filterName === '暖调' && sq2w.filterBias === 0 && sq2w.filterActive === true &&
      sq2w.comp === sq2base.comp && sq2w.tip.indexOf('暖调') >= 0 && sq2w.tip.indexOf('不改变曝光补偿') >= 0 &&
      $('filterAdvice').textContent.indexOf('暖调') >= 0 && $('filterAdvice').textContent.indexOf('只改色调') >= 0,
      'comp=' + sq2w.comp + ' base=' + sq2base.comp + ' tip=' + sq2w.tip.slice(0, 90));
    fbox2.querySelector('[data-filter="S2C"]').click();
    var sq2c = recommend(12, 1.2);
    t('2.0.50 SQUARE 2 冷调同理参与推荐：filter=S2C/冷调/仍然无补偿偏移，chip 选中', sq2c.filter === 'S2C' && sq2c.filterName === '冷调' && sq2c.filterBias === 0 && sq2c.comp === '—' &&
      $('filterChips').querySelector('[data-filter="S2C"]').classList.contains('on') && $('filterAdvice').textContent.indexOf('冷调') >= 0);
    t('2.0.50 SQUARE 2 参考表：色调滤镜标题/注意行 + 关闭/暖调/冷调 3 行；AI 规格与滤镜说明含真实机制（非 LED/非 evBias）',
      $('refFxHead').textContent.indexOf('色调滤镜') >= 0 && $('refFxNote').textContent.indexOf('镜头前') >= 0 &&
      [].map.call($('refFxBody').querySelectorAll('tr td:first-child'), function (td) { return td.textContent; }).join(',') === '关闭,暖调,冷调' &&
      aiModelBrief().indexOf('可用滤镜：关闭') >= 0 && aiModelBrief().indexOf('S2W（暖调') >= 0 && aiModelBrief().indexOf('S2C（冷调') >= 0 &&
      aiFilterBrief().indexOf('evBias=0') >= 0 && aiFilterBrief().indexOf('镜头前') >= 0 && aiFilterBrief().indexOf('不改变曝光补偿') >= 0);
    t('2.0.50 SQUARE 2 AI 回包归一化：暖调/冷调/关闭 可识别，mini99 的 FG 与非本机名称被拒绝',
      aiNormalizeFilter('暖调', curModel()) === 'S2W' && aiNormalizeFilter('冷调', curModel()) === 'S2C' &&
      aiNormalizeFilter('关闭', curModel()) === '常规' && aiNormalizeFilter('常规', curModel()) === '常规' &&
      aiNormalizeFilter('FG', curModel()) === '' && aiNormalizeFilter('橙滤片', curModel()) === '');
    fbox2.querySelector('[data-filter="常规"]').click();
    t('2.0.50 SQUARE 2 点回关闭：filter=常规、filterName=关闭、filterActive=true、无补偿偏移',
      recommend(12, 1.2).filter === '常规' && recommend(12, 1.2).filterName === '关闭' && recommend(12, 1.2).filterActive === true &&
      recommend(12, 1.2).comp === '—' && filterSel === '常规');
    // --- SQ6 ---
    setModel('sq6'); filterSel = '常规'; setEV(12); setDist(1.2); render();
    var fbox6 = $('filterChips');
    var labels6 = [].map.call(fbox6.querySelectorAll('button'), function (b) { return b.textContent; }).join(',');
    t('2.0.50 SQ6 显示滤镜行：关闭/橙滤片/紫滤片/绿滤片 4 个 chip，标题与基准说明按闪光滤色片更新',
      labels6 === '关闭,橙滤片,紫滤片,绿滤片' && filterSel === '常规' && $('filterAdvice').textContent.indexOf('滤镜 关闭') === 0 &&
      $('filterLabelText').textContent.indexOf('闪光灯滤色片') >= 0 && $('filterAdvice').textContent.indexOf('闪光灯') >= 0,
      labels6 + ' | ' + $('filterLabelText').textContent);
    var sq6base = recommend(12, 1.2);
    fbox6.querySelector('[data-filter="SQ6O"]').click();
    var sq6off = recommend(12, 1.2);
    t('2.0.50 SQ6 EV12 推荐闪光关：选橙滤片 → filter 保留 SQ6O/橙滤片，但 filterActive=false，不改补偿，给出“不生效”警告',
      sq6off.flash === '关' && sq6off.filter === 'SQ6O' && sq6off.filterName === '橙滤片' && sq6off.filterBias === 0 &&
      sq6off.filterActive === false && sq6off.comp === sq6base.comp &&
      sq6off.warnings.some(function (w) { return w.id === 'filterInactive'; }) && sq6off.tip.indexOf('不会染色') >= 0 &&
      $('filterAdvice').textContent.indexOf('不会染色') >= 0, 'flash=' + sq6off.flash + ' comp=' + sq6off.comp + ' tip=' + sq6off.tip.slice(0, 110));
    setEV(9.5); render();
    var sq6on = recommend(9.5, 1.2);
    t('2.0.50 SQ6 EV9.5 推荐闪光开：橙滤片 filterActive=true，参与染色提示；不加补偿偏移，不含未生效警告；点名自动模式提示',
      sq6on.flash === '开' && sq6on.filter === 'SQ6O' && sq6on.filterActive === true && sq6on.filterBias === 0 && sq6on.comp === '—' &&
      !sq6on.warnings.some(function (w) { return w.id === 'filterInactive'; }) && sq6on.tip.indexOf('橙滤片') >= 0 &&
      sq6on.tip.indexOf('自动模式') >= 0 && $('filterAdvice').textContent.indexOf('橙滤片') >= 0 && $('filterAdvice').textContent.indexOf('自动模式') >= 0,
      'flash=' + sq6on.flash + ' comp=' + sq6on.comp + ' tip=' + sq6on.tip.slice(0, 130));
    t('2.0.50 SQ6 参考表：闪光灯滤色片标题/暗处注意 + 关闭/橙/紫/绿 4 行；AI 规格与滤镜说明含真实机制',
      $('refFxHead').textContent.indexOf('闪光灯滤色片') >= 0 && $('refFxNote').textContent.indexOf('自动模式') >= 0 &&
      [].map.call($('refFxBody').querySelectorAll('tr td:first-child'), function (td) { return td.textContent; }).join(',') === '关闭,橙滤片,紫滤片,绿滤片' &&
      aiModelBrief().indexOf('可用滤镜：关闭') >= 0 && aiModelBrief().indexOf('SQ6O（橙滤片') >= 0 && aiModelBrief().indexOf('SQ6G（绿滤片') >= 0 &&
      aiFilterBrief().indexOf('闪光灯滤色片') >= 0 && aiFilterBrief().indexOf('evBias=0') >= 0 && aiFilterBrief().indexOf('自动模式（Auto）') >= 0);
    t('2.0.50 SQ6 AI 回包归一化：橙/紫/绿滤片与代号可识别，关闭→常规，暖调与 mini99 的 FG 被拒绝',
      aiNormalizeFilter('橙滤片', curModel()) === 'SQ6O' && aiNormalizeFilter('SQ6P', curModel()) === 'SQ6P' &&
      aiNormalizeFilter('紫滤片', curModel()) === 'SQ6P' && aiNormalizeFilter('绿滤片', curModel()) === 'SQ6G' &&
      aiNormalizeFilter('关闭', curModel()) === '常规' && aiNormalizeFilter('暖调', curModel()) === '' && aiNormalizeFilter('FG', curModel()) === '');
    t('2.0.50 系统提示词按多机型更新：保留各机型滤镜机制说明，不再把全部滤镜说成 mini99 LED',
      aiSystemPrompt().indexOf('SQ6 闪光灯滤色片只在闪光触发时染色') >= 0 && aiSystemPrompt().indexOf('SQUARE 2 色调滤镜只改色调、不改变补偿') >= 0 &&
      aiSystemPrompt().indexOf('mini 99 色彩效果才按 evBias 额外压暗补偿') >= 0 && aiSystemPrompt().indexOf('当前机型的滤镜规则与经验') >= 0);
    // --- 无滤镜机型 & 切机型重置 ---
    fbox6.querySelector('[data-filter="SQ6G"]').click();
    setModel('square2'); setEV(12);
    t('2.0.50 从 SQ6 带滤镜切到 SQUARE 2：滤镜重置为关闭，chips 切换为 SQUARE 2 的 3 项',
      filterSel === '常规' && $('filterChips').querySelectorAll('button').length === 3 &&
      $('filterAdvice').textContent.indexOf('滤镜 关闭') === 0 && recommend(12, 1.2).comp === '—');
    setModel('mini12'); setEV(12);
    t('2.0.50 没有可手动选滤镜的机型（mini 12）：滤镜行隐藏、AI 归一化拒绝暖调/橙滤片、规格说明无滤镜',
      $('filterRow').style.display === 'none' && aiNormalizeFilter('暖调', curModel()) === '' && aiNormalizeFilter('橙滤片', curModel()) === '' &&
      aiModelBrief().indexOf('没有可手动选择的滤镜') >= 0 && aiFilterBrief().indexOf('没有可手动选择的滤镜') >= 0);
    setModel('mini99'); filterSel = '常规'; setEV(12); setDist(1.2); render();
    t('2.0.50 切回 mini99：滤镜仍 7 项、常规选中、FG 仍按 evBias 压暗补偿 0→D（旧行为不变）',
      $('filterRow').style.display !== 'none' && $('filterChips').querySelectorAll('button').length === 7 &&
      filterSel === '常规' && recommend(12, 1.2).comp === '0' &&
      ($('filterChips').querySelector('[data-filter="FG"]').click(), recommend(12, 1.2).comp === 'D' && recommend(12, 1.2).filterBias === -1));
    $('filterChips').querySelector('[data-filter="常规"]').click(); setEV(12); setDist(1.2); render();
    // ================= 2.0.36：AI 摄影助手（假桥，不联网） =================
    var PNG1 = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
    window.__fakeAiFrame = PNG1;
    localStorage.setItem('mini99_ai_cfg', JSON.stringify({ provider: 'glm', base: AI_PROVIDERS.glm.base, model: AI_PROVIDERS.glm.model, key: 'test-key', vision: true }));
    window.__lastAi = null;
    $('aiAsk').click();
    await sleep(150);
    var la = window.__lastAi;
    t('2.0.36 GLM 请求经原生桥发出', !!la && la.url === 'https://open.bigmodel.cn/api/paas/v4/chat/completions', la ? la.url : 'none');
    t('2.0.36 视觉请求带 image_url 与图片数据', !!la && la.body.indexOf('image_url') >= 0 && la.body.indexOf('data:image/png;base64,') >= 0);
    t('2.0.36 请求头带 Bearer Key', !!la && JSON.parse(la.headers).Authorization === 'Bearer test-key');
    t('2.0.36 prompt 带 MODELS 规格', !!la && la.body.indexOf('当前机型规格') >= 0 && la.body.indexOf('自动测光 LV') >= 0 && la.body.indexOf('推荐档位表') >= 0);
    t('2.0.36 prompt 带 CARE 拍摄注意事项', !!la && la.body.indexOf('拍摄注意事项') >= 0 && la.body.indexOf('显影约 90 秒') >= 0);
    t('2.0.36 prompt 带 FILTERS 滤镜经验', !!la && la.body.indexOf('绿调') >= 0 && la.body.indexOf('额外压暗') >= 0 && la.body.indexOf('非官方') >= 0);
    t('2.0.36 prompt 带本地画面统计 meanLuma/stats', !!la && la.body.indexOf('meanLuma') >= 0 && la.body.indexOf('stats') >= 0 && la.body.indexOf('warmCool') >= 0);
    var advice = { scene: '风景', subject: '远处层云与山脊', weather: '多云', light: '侧光', color: '偏冷', issues: ['远山略灰'],
      advice: '把补偿压到 D 并选蓝调 LB，阴天层次会更清楚。',
      recommend: { ev: 13.2, comp: 'D', mode: '常规', flash: '关', filter: 'LB', distance_m: 5, shutter: '1/250s' },
      warnings: ['手持稳一点'] };
    window.Mini99_onAiResponse(la.id, 200, JSON.stringify({ choices: [{ message: { content: '```json\n' + JSON.stringify(advice) + '\n```' } }] }));
    await sleep(50);
    t('2.0.36 AI 意见解析并显示（去代码围栏）',
      $('aiResult').style.display !== 'none' && $('aiOpinion').textContent.indexOf('把补偿压到 D') >= 0,
      $('aiOpinion').textContent.slice(0, 60));
    t('2.0.36 AI 推荐组合含 LB 与 EV 13.2',
      $('aiCombo').textContent.indexOf('LB') >= 0 && $('aiCombo').textContent.indexOf('13.2') >= 0, $('aiCombo').textContent);
    t('2.0.36 场景/天气/光线/色彩摘要显示',
      $('aiPills').textContent.indexOf('风景') >= 0 && $('aiPills').textContent.indexOf('多云') >= 0 &&
      $('aiPills').textContent.indexOf('侧光') >= 0 && $('aiPills').textContent.indexOf('偏冷') >= 0, $('aiPills').textContent);
    t('2.0.36 警示/提醒显示', $('aiWarn').textContent.indexOf('远山略灰') >= 0 && $('aiWarn').textContent.indexOf('手持稳一点') >= 0);
    t('2.0.36 采用按钮出现', $('aiApply').style.display !== 'none');
    $('aiApply').click();
    t('2.0.36 采用后 EV=13.2', $('evVal').textContent === '13.2' && String($('evNum').value) === '13.2',
      $('evVal').textContent + '/' + $('evNum').value);
    t('2.0.36 采用后滤镜=LB 且 chip/建议行跟随',
      filterSel === 'LB' && $('filterChips').querySelector('[data-filter="LB"]').classList.contains('on') &&
      $('filterAdvice').textContent.indexOf('LB') >= 0);
    // DeepSeek：文本模式（vision:false）只发本地统计，不发图片
    localStorage.setItem('mini99_ai_cfg', JSON.stringify({ provider: 'deepseek', base: AI_PROVIDERS.deepseek.base, model: AI_PROVIDERS.deepseek.model, key: 'test-key', vision: false }));
    window.__lastAi = null;
    $('aiAsk').click();
    await sleep(150);
    var ld = window.__lastAi;
    t('2.0.36 DeepSeek 发往 api.deepseek.com/chat/completions', !!ld && ld.url === 'https://api.deepseek.com/chat/completions', ld ? ld.url : 'none');
    t('2.0.36 文本模式不含 image_url 与图片数据', !!ld && ld.body.indexOf('image_url') < 0 && ld.body.indexOf('base64,') < 0);
    t('2.0.36 文本模式仍带画面统计与蒸馏知识',
      !!ld && ld.body.indexOf('meanLuma') >= 0 && ld.body.indexOf('拍摄注意事项') >= 0 &&
      ld.body.indexOf('绿调') >= 0 && ld.body.indexOf('文本模式') >= 0);
    t('2.0.36 文本模式状态标识', $('aiStatus').textContent.indexOf('文本模式') >= 0, $('aiStatus').textContent);
    t('2.0.36 新请求先清掉旧建议', $('aiApply').style.display === 'none' && $('aiResult').style.display === 'none');
    window.Mini99_onAiResponse(ld.id, 401, JSON.stringify({ error: { message: 'invalid api key' } }));
    await sleep(50);
    t('2.0.36 401 错误显示、不抛错',
      $('aiStatus').textContent.indexOf('失败') >= 0 && $('aiStatus').textContent.indexOf('401') >= 0 &&
      $('aiStatus').textContent.indexOf('invalid api key') >= 0, $('aiStatus').textContent.slice(0, 120));
    // Anthropic：/messages 协议，图片用 source.base64（不用 image_url）
    localStorage.setItem('mini99_ai_cfg', JSON.stringify({ provider: 'anthropic', base: AI_PROVIDERS.anthropic.base, model: AI_PROVIDERS.anthropic.model, key: 'test-key', vision: true }));
    window.__lastAi = null;
    $('aiAsk').click();
    await sleep(150);
    var lc = window.__lastAi;
    t('2.0.36 Claude 走 /messages、x-api-key 与 anthropic-version',
      !!lc && lc.url === 'https://api.anthropic.com/v1/messages' &&
      JSON.parse(lc.headers)['x-api-key'] === 'test-key' &&
      JSON.parse(lc.headers)['anthropic-version'] === '2023-06-01', lc ? lc.url : 'none');
    t('2.0.36 Claude 图片用 source.base64，不用 image_url',
      !!lc && lc.body.indexOf('"type":"image"') >= 0 && lc.body.indexOf('"type":"base64"') >= 0 &&
      lc.body.indexOf('image_url') < 0 && lc.body.indexOf('"max_tokens":4096') >= 0);
    window.Mini99_onAiResponse(lc.id, 200, JSON.stringify({ content: [{ type: 'text', text: JSON.stringify({ scene: '人物', weather: '室内', light: '柔和', color: '偏暖', advice: '靠近窗光，用暖调 WT。', recommend: { ev: '9', filter: 'WT' } }) }] }));
    await sleep(50);
    t('2.0.36 Claude 返回解析并显示', $('aiOpinion').textContent.indexOf('靠近窗光') >= 0 && $('aiCombo').textContent.indexOf('WT') >= 0,
      $('aiOpinion').textContent.slice(0, 40));
    t('2.0.36 Claude 推荐（ev 字符串 "9"）也可采用', $('aiApply').style.display !== 'none');
    $('aiApply').click();
    t('2.0.36 采用字符串 EV 与中文滤镜名 → EV9.0 / WT',
      $('evVal').textContent === '9.0' && filterSel === 'WT' &&
      $('filterChips').querySelector('[data-filter="WT"]').classList.contains('on'),
      $('evVal').textContent + ' / ' + filterSel);
    // 非标准 JSON：原样显示且不出现采用按钮
    localStorage.setItem('mini99_ai_cfg', JSON.stringify({ provider: 'glm', key: 'test-key', vision: true }));
    window.__lastAi = null;
    $('aiAsk').click();
    await sleep(150);
    var lg = window.__lastAi;
    window.Mini99_onAiResponse(lg.id, 200, JSON.stringify({ choices: [{ message: { content: '这次就不按 JSON 回答了，只是一段普通文字。' } }] }));
    await sleep(50);
    t('2.0.36 非 JSON 纯文本转为可读建议、无采用按钮',
      $('aiOpinion').textContent.indexOf('只是一段普通文字') >= 0 && $('aiApply').style.display === 'none',
      $('aiOpinion').textContent.slice(0, 40));
    // 没有 Key：不请求，并打开设置
    localStorage.removeItem('mini99_ai_cfg');
    var aiBefore = window.__aiCalls || 0;
    $('aiAsk').click();
    await sleep(30);
    t('2.0.36 无 Key 不发起请求并打开设置',
      (window.__aiCalls || 0) === aiBefore && $('settingsSheet').classList.contains('on') &&
      $('aiStatus').textContent.indexOf('API Key') >= 0, $('aiStatus').textContent.slice(0, 60));
    if (window.__closeSettings) window.__closeSettings();
    // AI 返回的 HTML 不应被当成标记执行（防注入）
    localStorage.setItem('mini99_ai_cfg', JSON.stringify({ provider: 'glm', key: 'test-key', vision: true }));
    window.__lastAi = null;
    $('aiAsk').click();
    await sleep(150);
    var lx = window.__lastAi;
    window.Mini99_onAiResponse(lx.id, 200, JSON.stringify({ choices: [{ message: { content: JSON.stringify({ scene: '<img src=x onerror=window.__xss=1>', advice: '<b>加粗不应生效</b>', recommend: { ev: 12, filter: '常规' } }) } }] }));
    await sleep(50);
    t('2.0.36 AI 文本按纯文本渲染（无注入）',
      $('aiOpinion').textContent.indexOf('<b>加粗不应生效</b>') >= 0 && !$('aiOpinion').querySelector('b') && !window.__xss,
      $('aiOpinion').innerHTML.slice(0, 80));
    // ================= 2.0.37：自动测光完成 → 推荐参数小卡片 + 是否保存 =================
    t('2.0.37 初始不显示参数卡片，弹窗/按钮齐全',
      !$('cardModal').classList.contains('on') && !!$('cardImg') && !!$('cardSave') && !!$('cardNo') && !!$('cardStatus'));
    setModel('mini99'); setDist(1.2); setEV(12);
    $('filterChips').querySelector('[data-filter="常规"]').click();
    // 2.0.38：造一张假的「测光画面」截图（240×320 渐变+太阳+树），验证卡片里真的画进了图
    window.__fakeCardFrame = (function () {
      var c = document.createElement('canvas'); c.width = 240; c.height = 320;
      var x = c.getContext('2d');
      var gr = x.createLinearGradient(0, 0, 0, 320);
      gr.addColorStop(0, '#7fb6ff'); gr.addColorStop(0.62, '#ffd9a8'); gr.addColorStop(1, '#4d7a52');
      x.fillStyle = gr; x.fillRect(0, 0, 240, 320);
      x.fillStyle = '#fff3b0'; x.beginPath(); x.arc(180, 70, 28, 0, Math.PI * 2); x.fill();
      x.fillStyle = '#315c3a'; x.fillRect(0, 230, 240, 90);
      x.fillStyle = '#24472d'; x.beginPath(); x.moveTo(30, 230); x.lineTo(90, 150); x.lineTo(150, 230); x.fill();
      return c.toDataURL('image/png');
    })();
    var cardFrameCallsBefore = callsOf('captureCardFrame').length;
    var meterFrameCallsBefore = callsOf('captureMeterFrame').length;
    var allSw = $('autoAllSwitch');
    allSw.checked = true; allSw.dispatchEvent(new Event('change'));
    await sleep(300);
    t('2.0.37 一键自动进入原生扫描', $('autoScan').classList.contains('on') && allSw.checked);
    await sleep(3300);
    t('2.0.37 扫描结束自动弹出参数卡片（PNG data URL）',
      $('cardModal').classList.contains('on') && !!cardUrl && cardUrl.indexOf('data:image/png;base64,') === 0,
      (cardUrl || '').slice(0, 30) + ' len=' + cardUrl.length);
    t('2.0.38 自动测光结束时按取景孔抓帧（captureCardFrame）并画进卡片',
      callsOf('captureCardFrame').length === cardFrameCallsBefore + 1 &&
      callsOf('captureMeterFrame').length === meterFrameCallsBefore &&
      lastCardInfo.shot === true && lastCardFrame === window.__fakeCardFrame,
      'shot=' + (lastCardInfo && lastCardInfo.shot) + ' frame=' + String(lastCardFrame).slice(0, 22));
    var rExp = recommend(12, 1.2);
    t('2.0.37 卡片内容 = 当前推荐组合（EV/快门/补偿/焦档/模式/闪光/滤镜/距离/取景宽/提示）',
      !!lastCardInfo && lastCardInfo.ev === '12.0' && lastCardInfo.shutter === rExp.shutter && lastCardInfo.comp === '0' &&
      lastCardInfo.focus === rExp.focus.label && lastCardInfo.mode === rExp.mode && lastCardInfo.flash === rExp.flash &&
      lastCardInfo.filter === '常规' && lastCardInfo.distance === '1.2 m' && lastCardInfo.width === rExp.width &&
      lastCardInfo.tip === rExp.tip && lastCardInfo.model.indexOf('mini 99') >= 0,
      JSON.stringify(lastCardInfo).slice(0, 200));
    t('2.0.37 扫描结束后一键自动已复位',
      !allSw.checked && !$('autoSwitch').checked && !$('distSwitch').checked &&
      !$('autoScan').classList.contains('on') && !$('scanResult').classList.contains('on'));
    var ci = $('cardImg');
    for (var cw = 0; cw < 30 && !(ci.complete && ci.naturalWidth > 0); cw++) await sleep(50);
    var expH = 1440 + Math.round(936 * 320 / 240);   // 假截图 240×320 竖幅 → 面板 1248 高 → 总高 2688
    t('2.0.38 卡片图可解码（1080 宽；高度随竖幅截图比例 = 1440+PH）',
      ci.complete && ci.naturalWidth === 1080 && ci.naturalHeight === expH,
      ci.naturalWidth + 'x' + ci.naturalHeight + ' exp ' + expH);
    // 保存成功路径（假原生桥）
    var saveCallsBefore = callsOf('saveCardImage').length;
    $('cardSave').click();
    await sleep(40);
    var cs = window.__lastCardSave;
    t('2.0.37 「保存图片」调用原生 saveCardImage（dataUrl + instax-*.png 文件名）',
      callsOf('saveCardImage').length === saveCallsBefore + 1 && !!cs && cs.dataUrl === cardUrl && /^instax-.*\.png$/.test(cs.filename),
      cs ? cs.filename : 'none');
    t('2.0.37 保存中按钮禁用并提示', $('cardSave').disabled === true && $('cardStatus').textContent.indexOf('正在保存') >= 0,
      $('cardStatus').textContent);
    window.Mini99_onCardSaved(cs.id, true, '已保存到相册：Pictures/instax-lightmeter/' + cs.filename);
    await sleep(40);
    t('2.0.37 原生保存成功回调显示结果 + toast',
      $('cardStatus').textContent.indexOf('已保存到相册') >= 0 && $('toast').textContent.indexOf('已保存') >= 0,
      $('cardStatus').textContent);
    await sleep(1400);
    t('2.0.37 保存成功后自动关闭卡片', !$('cardModal').classList.contains('on'));
    // 选 FG 再生成：卡片数据跟随滤镜（补偿 D、滤镜名、tip 含绿调）
    $('filterChips').querySelector('[data-filter="FG"]').click();
    var again = await showParamCard(window.__fakeCardFrame);
    t('2.0.37 可再次显示卡片（跟随 FG）',
      again === true && $('cardModal').classList.contains('on') && lastCardInfo.shot === true && lastCardFrame === window.__fakeCardFrame);
    t('2.0.37 卡片随所选滤镜变化（FG → 补偿 D / 滤镜 FG 绿调 / tip 含绿调）',
      lastCardInfo.comp === 'D' && lastCardInfo.compBase === '0' && lastCardInfo.filter === 'FG 绿调' &&
      lastCardInfo.filterCode === 'FG' && lastCardInfo.tip.indexOf('绿调') >= 0,
      JSON.stringify({ comp: lastCardInfo.comp, filter: lastCardInfo.filter }));
    var saves2 = callsOf('saveCardImage').length;
    $('cardNo').click();
    t('2.0.37 点「不保存」关闭卡片且不调用保存',
      !$('cardModal').classList.contains('on') && callsOf('saveCardImage').length === saves2);
    // 保存失败路径：卡片保留并显示失败原因
    await showParamCard(window.__fakeCardFrame);
    $('cardSave').click();
    await sleep(40);
    var cf = window.__lastCardSave;
    window.Mini99_onCardSaved(cf.id, false, '保存失败：系统相册拒绝写入');
    await sleep(40);
    t('2.0.37 保存失败显示原因、卡片保留、按钮恢复',
      $('cardStatus').textContent.indexOf('保存失败') >= 0 && $('cardModal').classList.contains('on') && $('cardSave').disabled === false,
      $('cardStatus').textContent);
    hideParamCard();
    // 2.0.50：SQUARE 2 / SQ6 的滤镜也进入推荐卡片与提示（用户可见名称、不露内部代号）
    setModel('square2'); filterSel = 'S2W'; setEV(12); setDist(1.2); render();
    await showParamCard(window.__fakeCardFrame);
    t('2.0.50 SQUARE 2 卡片随所选滤镜变化：滤镜=暖调（非代号）、tip 含暖调/不改变曝光补偿',
      lastCardInfo.filter === '暖调' && lastCardInfo.filterCode === 'S2W' && lastCardInfo.tip.indexOf('暖调') >= 0 &&
      lastCardInfo.tip.indexOf('不改变曝光补偿') >= 0 && lastCardInfo.comp === '—', lastCardInfo.filter + ' / ' + lastCardInfo.comp);
    hideParamCard();
    setModel('sq6'); setEV(12); setDist(1.2); render();
    $('filterChips').querySelector('[data-filter="SQ6O"]').click();
    await showParamCard(window.__fakeCardFrame);
    t('2.0.50 SQ6 卡片在闪光关时标出「橙滤片（未生效）」，filterCode=SQ6O，tip 含不会染色',
      lastCardInfo.filter === '橙滤片（未生效）' && lastCardInfo.filterCode === 'SQ6O' &&
      lastCardInfo.flash === '关' && lastCardInfo.tip.indexOf('不会染色') >= 0, lastCardInfo.filter + ' / ' + lastCardInfo.flash);
    hideParamCard();
    setModel('mini99'); filterSel = '常规'; setEV(12); setDist(1.2); render();
    // 2.0.38：拿不到画面 → 占位卡片（仍可生成/保存）
    var noShotOk = await showParamCard('');
    for (var nw = 0; nw < 40 && !($('cardImg').complete && $('cardImg').naturalHeight === 2000); nw++) await sleep(25);
    var nimg = $('cardImg');
    t('2.0.38 没有测光画面时仍生成卡片（占位面板，1080×2000，不报错）',
      noShotOk === true && $('cardModal').classList.contains('on') && lastCardInfo.shot === false && lastCardFrame === '' &&
      cardUrl.indexOf('data:image/png;base64,') === 0 && lastCardInfo.ev === '12.0' &&
      nimg.naturalWidth === 1080 && nimg.naturalHeight === 2000,
      nimg.naturalWidth + 'x' + nimg.naturalHeight);
    hideParamCard();
    // 2.0.38：抓帧期间用户取消 → 不再弹卡片（scanToken 守卫）
    window.__cardFrameDelay = 700;
    setEV(12); setDist(1.2);
    allSw.checked = true; allSw.dispatchEvent(new Event('change'));
    await sleep(3300);                       // 3.2s 扫描到点 → 正在等抓帧回调（700ms）
    t('2.0.38 抓帧期间仍是扫描态、尚未弹卡片',
      $('autoScan').classList.contains('on') && !$('cardModal').classList.contains('on'));
    allSw.checked = false; allSw.dispatchEvent(new Event('change'));   // 用户取消
    await sleep(900);                        // 抓帧回调这时才到，但 token 已变
    t('2.0.38 抓帧期间取消后不再弹出卡片、已复位',
      !$('cardModal').classList.contains('on') && !$('autoScan').classList.contains('on') && !allSw.checked);
    t('2.0.38 取消后扫描锁已释放（scanRunning=false，可再次一键自动）', scanRunning === false);
    window.__cardFrameDelay = 0;
    hideParamCard();
    $('filterChips').querySelector('[data-filter="常规"]').click(); setEV(12);
    // ================= 2.0.39：设置里 AI 折叠 + 自动评估开关 + AI 建议进卡片 =================
    var foldBody = $('aiCfgBody'), foldBtn = $('aiFoldBtn');
    t('2.0.39 设置里有 AI 摄影助手折叠按钮 + 自动评估开关',
      !!foldBtn && !!foldBody && !!$('aiAuto') && foldBtn.getAttribute('aria-expanded') === 'true' &&
      !foldBody.classList.contains('folded') && $('aiAuto').checked === false);
    foldBtn.click();
    t('2.0.39 点折叠按钮收起 AI 配置并记住状态',
      foldBody.classList.contains('folded') && foldBtn.getAttribute('aria-expanded') === 'false' &&
      foldBtn.textContent.indexOf('展开') >= 0 && localStorage.getItem('mini99_ai_fold') === '1');
    foldBtn.click();
    t('2.0.39 再点展开恢复、状态写回 0',
      !foldBody.classList.contains('folded') && foldBtn.getAttribute('aria-expanded') === 'true' &&
      foldBtn.textContent.indexOf('收起') >= 0 && localStorage.getItem('mini99_ai_fold') === '0');
    $('aiAuto').checked = true; $('aiAuto').dispatchEvent(new Event('change'));
    var cfgAuto = JSON.parse(localStorage.getItem('mini99_ai_cfg') || '{}');
    t('2.0.39 打开「自动评估」写进 mini99_ai_cfg.auto 且标签带「自动」',
      cfgAuto.auto === true && $('aiTag').textContent.indexOf('自动') >= 0, JSON.stringify(cfgAuto).slice(0, 140));
    // 把扫描时长临时调到 1 秒（走的设置里同一个监听器），跑自动评估两轮
    var sd = $('scanDur'); sd.value = '1'; sd.dispatchEvent(new Event('input'));
    setModel('mini99'); setDist(1.2); setEV(12);
    $('filterChips').querySelector('[data-filter="常规"]').click();
    window.__lastAi = null;
    allSw.checked = true; allSw.dispatchEvent(new Event('change'));
    await sleep(1500);
    var la2 = window.__lastAi;
    t('2.0.39 自动评估：扫描结束自动发出 AI 请求（带测光画面）',
      !!la2 && la2.url.indexOf('open.bigmodel.cn/api/paas/v4/chat/completions') >= 0 &&
      la2.body.indexOf('image_url') >= 0 && la2.body.indexOf(window.__fakeCardFrame) >= 0 &&
      JSON.parse(la2.headers).Authorization === 'Bearer test-key', la2 ? la2.url : 'none');
    t('2.0.39 评估中：卡片显示 AI 段落占位、保存按钮禁用',
      $('cardModal').classList.contains('on') && !!lastCardInfo && lastCardInfo.ai === 'pending' &&
      lastCardInfo.aiText.indexOf('正在评估') >= 0 && lastCardInfo.height > 2688 &&
      $('cardSave').disabled === true && $('cardSave').textContent.indexOf('AI 评估中') >= 0 &&
      $('cardStatus').textContent.indexOf('AI 正在评估') >= 0,
      'ai=' + (lastCardInfo && lastCardInfo.ai) + ' h=' + (lastCardInfo && lastCardInfo.height) + ' btn=' + $('cardSave').textContent);
    var autoAdvice = { scene: '人物', subject: '窗边的人', weather: '室内', light: '柔和侧光', color: '偏暖', issues: ['背景略暗'],
      advice: '让人物靠近窗光，补偿用 D，适合暖调 WT。',
      recommend: { ev: 11.2, comp: 'D', mode: '室内', flash: '自动', filter: 'WT', distance_m: 1.5, shutter: '1/60s' },
      warnings: ['手持要稳'] };
    window.Mini99_onAiResponse(la2.id, 200, JSON.stringify({ choices: [{ message: { content: JSON.stringify(autoAdvice) } }] }));
    await sleep(200);
    for (var aw = 0; aw < 40 && !($('cardImg').complete && $('cardImg').naturalHeight === lastCardInfo.height); aw++) await sleep(25);
    t('2.0.39 AI 建议写进卡片（分段意见 + AI 判断 + 推荐组合 + 逐条提醒）',
      !!lastCardInfo && lastCardInfo.ai === 'ok' && lastCardInfo.aiText.indexOf('靠近窗光') >= 0 &&
      lastCardInfo.aiText.indexOf('AI 推荐组合：EV 11.2') >= 0 && lastCardInfo.aiText.indexOf('滤镜 WT 暖调') >= 0 &&
      lastCardInfo.aiNotes === 2 && lastCardInfo.aiText.indexOf('• 背景略暗') >= 0 && lastCardInfo.aiText.indexOf('• 手持要稳') >= 0 &&
      lastCardInfo.aiTag === 'GLM' &&
      lastCardInfo.aiText.indexOf('AI 判断：场景：人物 · 主体：窗边的人 · 天气：室内 · 光线：柔和侧光 · 色彩：偏暖') >= 0 &&
      lastCardInfo.aiText.indexOf('距离 1.5m') >= 0 && lastCardInfo.aiText.indexOf('快门 1/60s') >= 0,
      (lastCardInfo ? lastCardInfo.aiText : '').slice(0, 140));
    t('2.0.39 带 AI 段的卡片更高、已重画且可保存',
      lastCardInfo.height > 2688 && $('cardImg').naturalHeight === lastCardInfo.height && $('cardImg').naturalWidth === 1080 &&
      $('cardSave').disabled === false && $('cardSave').textContent === '保存图片' && $('cardModal').classList.contains('on'),
      'h=' + lastCardInfo.height + ' img=' + $('cardImg').naturalWidth + 'x' + $('cardImg').naturalHeight);
    t('2.0.39 自动评估结果也进 hero 的 AI 结果区（可手动采用）',
      $('aiOpinion').textContent.indexOf('靠近窗光') >= 0 && $('aiApply').style.display !== 'none' &&
      !!aiSuggestion && aiSuggestion.filter === 'WT');
    hideParamCard();
    // 自动评估失败：卡片写入失败原因、仍可保存
    window.__lastAi = null;
    allSw.checked = true; allSw.dispatchEvent(new Event('change'));
    await sleep(1500);
    var la3 = window.__lastAi;
    t('2.0.39 第二轮自动评估请求已发出', !!la3 && la3.id !== la2.id);
    window.Mini99_onAiResponse(la3.id, 401, JSON.stringify({ error: { message: 'invalid api key' } }));
    await sleep(200);
    for (var ax = 0; ax < 40 && !($('cardImg').complete && $('cardImg').naturalHeight === lastCardInfo.height); ax++) await sleep(25);
    t('2.0.39 自动评估失败：卡片写入失败原因、仍可保存',
      !!lastCardInfo && lastCardInfo.ai === 'error' && lastCardInfo.aiText.indexOf('未成功') >= 0 &&
      lastCardInfo.aiText.indexOf('401') >= 0 && lastCardInfo.aiText.indexOf('invalid api key') >= 0 &&
      $('cardSave').disabled === false && $('cardImg').naturalHeight === lastCardInfo.height &&
      $('aiApply').style.display === 'none' && $('aiResult').style.display === 'none',
      (lastCardInfo ? lastCardInfo.aiText : '').slice(0, 140));
    hideParamCard();
    // 关闭自动评估：卡片不带 AI 段、也不再发请求
    $('aiAuto').checked = false; $('aiAuto').dispatchEvent(new Event('change'));
    var aiCallsOff = window.__aiCalls || 0;
    window.__lastAi = null;
    allSw.checked = true; allSw.dispatchEvent(new Event('change'));
    await sleep(1500);
    t('2.0.39 关闭自动评估后：不发 AI 请求、卡片无 AI 段、高度回到截图版',
      JSON.parse(localStorage.getItem('mini99_ai_cfg') || '{}').auto === false &&
      (window.__aiCalls || 0) === aiCallsOff && window.__lastAi === null && $('cardModal').classList.contains('on') &&
      lastCardInfo.ai === 'none' && lastCardInfo.aiText === '' && lastCardInfo.height === 2688 && $('cardSave').disabled === false,
      'ai=' + (lastCardInfo && lastCardInfo.ai) + ' h=' + (lastCardInfo && lastCardInfo.height) + ' calls=' + ((window.__aiCalls || 0) - aiCallsOff));
    hideParamCard();
    sd.value = '3.2'; sd.dispatchEvent(new Event('input'));
    // ================= 2.0.40：AI 建议完整上卡（不再截断 10 行） =================
    var longAdvice = '【长建议回归】' + '把相机放在三脚架上，使用室内模式慢同步闪光，主体控制在 1.5m 左右并让焦档回到标准。'.repeat(12) + '【建议结尾标记END】';
    var longState = { status: 'ok', tag: 'DeepSeek', advice: longAdvice, judge: '室内 · 偏冷 · 绿纱窗强光',
      combo: 'EV 4.1 · 补偿 L+ · 模式 室内 · 闪光 开 · 滤镜 常规 · 距离 1.5m · 快门 1/4s',
      issues: ['暗光下慢快门需三脚架', '窗面绿色纱网让画面偏绿', '近处白袋与墙面高光可能溢出', '提醒结尾标记TAIL'] };
    var longOk = await showParamCard(window.__fakeCardFrame, longState);
    var longLines = lastCardInfo.aiText.split('\n');
    var expLongH = 1440 + 1248 + 22 + lastCardInfo.aiHeight;
    t('2.0.40 超长 AI 建议完整进卡片（不被 10 行截断）',
      longOk === true && lastCardInfo.ai === 'ok' && lastCardInfo.aiText.indexOf('【建议结尾标记END】') >= 0 &&
      lastCardInfo.aiText.indexOf('提醒结尾标记TAIL') >= 0 && lastCardInfo.aiText.indexOf('…') < 0 &&
      lastCardInfo.aiText.indexOf('AI 判断：室内 · 偏冷 · 绿纱窗强光') >= 0 && lastCardInfo.aiText.indexOf('快门 1/4s') >= 0 &&
      lastCardInfo.aiParagraphs >= 4 && lastCardInfo.aiNotes === 4 && lastCardInfo.aiHeight > 0 &&
      longLines.length > 10,
      'lines=' + longLines.length + ' tail=' + lastCardInfo.aiText.slice(-30));
    for (var lw = 0; lw < 40 && !($('cardImg').complete && $('cardImg').naturalHeight === lastCardInfo.height); lw++) await sleep(25);
    t('2.0.40 长建议卡片高度随行数增长且图片可解码（1080 宽）',
      lastCardInfo.height === expLongH && $('cardImg').naturalHeight === expLongH && $('cardImg').naturalWidth === 1080,
      'h=' + lastCardInfo.height + ' exp=' + expLongH + ' img=' + $('cardImg').naturalHeight);
    hideParamCard();
    // ================= 2.0.41：AI 回包宽容解析 + 阅读版式（代码不外露、长文分段） =================
    var dirtyAdvice = '这是低照度室内静物。\n把相机放在台面上，用室内模式慢同步闪光。\n模特说"别动"，再按一次快门。';
    var dirtyRaw = '好的，下面是要点：\n```json\n{"scene":"静物","subject":"意式咖啡机（Rocket Espresso Appartamento）局部特写","weather":"室内环境光","light":"顶部漫射光","color":"中性偏冷","issues":["主体是抛光不锈钢，直闪会过曝","所选 LL 漏光随机且会加亮"],"advice":"' + dirtyAdvice + '","recommend":{"ev":4.2,"comp":"L","mode":"室内","flash":"开","filter":"常规","distance_m":1.2,"shutter":"1s",},"warnings":["手持极易抖糊","镜头拉近到 1.2–1.5m"],}\n```\n希望有帮助';
    var dirtyObj = aiParseAdvice(dirtyRaw);
    t('2.0.41 宽容解析：裸换行 + 未转义引号 + 尾逗号 + 前后寒暄都能还原成结构化建议',
      !!dirtyObj && dirtyObj.advice.indexOf('模特说"别动"') >= 0 && dirtyObj.scene === '静物' &&
      dirtyObj.issues.length === 2 && dirtyObj.warnings.length === 2 &&
      dirtyObj.recommend.ev === 4.2 && dirtyObj.recommend.filter === '常规',
      dirtyObj ? ('advice=' + dirtyObj.advice.slice(0, 30) + ' rec=' + JSON.stringify(dirtyObj.recommend)) : 'null');
    var curlyRaw = "```json\n{\u201cscene\u201d:\u201c静物\u201d,\u201cadvice\u201d:\u201c用室内模式，慢同步闪光。\u201d,\u201crecommend\u201d:{\u201cev\u201d:4.2,\u201ccomp\u201d:\u201cL\u201d,}}\n```";
    var curlyObj = aiParseAdvice(curlyRaw);
    t('2.0.41 宽容解析：弯引号当结构引号、尾逗号也能还原',
      !!curlyObj && curlyObj.scene === '静物' && curlyObj.advice.indexOf('慢同步闪光') >= 0 && curlyObj.recommend.ev === 4.2,
      curlyObj ? JSON.stringify(curlyObj).slice(0, 100) : 'null');
    var dirtyView = aiBuildView(dirtyObj, dirtyRaw, { short: 'DeepSeek' }, curModel());
    t('2.0.41 可读视图：建议按句分段、五项判断 / 七个参数 / 四条提醒各自成型',
      dirtyView.paragraphs.length >= 3 && dirtyView.facts.length === 5 && dirtyView.params.length === 7 &&
      dirtyView.notes.length === 4 && dirtyView.tag === 'DeepSeek' && dirtyView.paragraphs.join('').indexOf('"别动"') >= 0,
      'p=' + dirtyView.paragraphs.length + ' facts=' + dirtyView.facts.length + ' params=' + dirtyView.params.length + ' notes=' + dirtyView.notes.length);
    var dirtySt = aiCardStateFromResult({ ok: true, obj: dirtyObj, raw: dirtyRaw }, { short: 'DeepSeek' });
    var dirtyOk = await showParamCard(window.__fakeCardFrame, dirtySt);
    for (var dw = 0; dw < 40 && !($('cardImg').complete && $('cardImg').naturalHeight === lastCardInfo.height); dw++) await sleep(25);
    t('2.0.41 卡片：AI 段不再出现 JSON 源码，改为分段正文 / 参数格 / 逐条提醒',
      dirtyOk === true && lastCardInfo.ai === 'ok' && lastCardInfo.aiTag === 'DeepSeek' &&
      lastCardInfo.aiText.indexOf('"scene"') < 0 && lastCardInfo.aiText.indexOf('{') < 0 && lastCardInfo.aiText.indexOf('}') < 0 &&
      lastCardInfo.aiParagraphs === dirtyView.paragraphs.length && lastCardInfo.aiParams === 7 && lastCardInfo.aiNotes === 4 &&
      lastCardInfo.aiText.indexOf('• 主体是抛光不锈钢，直闪会过曝') >= 0 &&
      lastCardInfo.height === 1440 + 1248 + 22 + lastCardInfo.aiHeight && lastCardInfo.aiHeight > 500 &&
      $('cardImg').naturalHeight === lastCardInfo.height && $('cardImg').naturalWidth === 1080 && $('cardSave').disabled === false,
      'h=' + lastCardInfo.height + ' aiH=' + lastCardInfo.aiHeight + ' p=' + lastCardInfo.aiParagraphs + ' txt=' + lastCardInfo.aiText.slice(0, 70));
    hideParamCard();
    // ================= 2.0.42：AI 推荐组合也过实机可用性（B门关闪限制） =================
    var bulbBadObj = { scene: '静物', subject: '意式咖啡机局部', weather: '室内环境光', light: '顶光偏硬', color: '偏冷',
      advice: '低照度静物可试 B 门长曝光。', recommend: { ev: 4.0, comp: 'B 门', mode: 'B 门', flash: '关', filter: '常规', distance_m: 1.2, shutter: '1s' }, warnings: [] };
    var bulbBadSt = aiCardStateFromResult({ ok: true, obj: bulbBadObj, raw: JSON.stringify(bulbBadObj) }, { short: 'DeepSeek' });
    var bulbBadOk = await showParamCard(window.__fakeCardFrame, bulbBadSt);
    for (var bwd = 0; bwd < 40 && !($('cardImg').complete && $('cardImg').naturalHeight === lastCardInfo.height); bwd++) await sleep(25);
    t('2.0.42 AI 回包写「补偿 B 门 / 闪光关」：卡片修正为 补偿 0 / 模式 B 门 / 闪光关，并附说明书提醒',
      bulbBadOk === true && lastCardInfo.ai === 'ok' &&
      lastCardInfo.aiText.indexOf('补偿 0') >= 0 && lastCardInfo.aiText.indexOf('模式 B 门') >= 0 && lastCardInfo.aiText.indexOf('闪光 关') >= 0 &&
      lastCardInfo.aiText.indexOf('补偿 B 门') < 0 && lastCardInfo.aiText.indexOf('B 门是拍摄模式，不是补偿档') >= 0 &&
      lastCardInfo.aiNotes === 1 && lastCardInfo.aiParams === 7 &&
      lastCardInfo.height === 1440 + 1248 + 22 + lastCardInfo.aiHeight,
      lastCardInfo ? lastCardInfo.aiText.replace(/\n/g, ' | ').slice(0, 220) : 'none');
    hideParamCard();
    var bulbBad2 = { scene: '静物', subject: '意式咖啡机局部', weather: '室内环境光', light: '顶光偏硬', color: '偏冷',
      advice: '想提亮暗部，用 L+ 和 B 门长曝光。', recommend: { ev: 4.0, comp: 'L+', mode: 'B 门', flash: '关', filter: '常规', distance_m: 1.2, shutter: '1s' }, warnings: [] };
    var bulbBad2St = aiCardStateFromResult({ ok: true, obj: bulbBad2, raw: JSON.stringify(bulbBad2) }, { short: 'DeepSeek' });
    var bulbBad2Ok = await showParamCard(window.__fakeCardFrame, bulbBad2St);
    for (var bwd2 = 0; bwd2 < 40 && !($('cardImg').complete && $('cardImg').naturalHeight === lastCardInfo.height); bwd2++) await sleep(25);
    t('2.0.42 AI 回包写「B门 + L+ + 闪光关」：卡片改成 闪光 开（强制闪光），并提醒要关闪须回常规补偿',
      bulbBad2Ok === true && lastCardInfo.ai === 'ok' && lastCardInfo.aiText.indexOf('补偿 L+') >= 0 &&
      lastCardInfo.aiText.indexOf('模式 B 门') >= 0 && lastCardInfo.aiText.indexOf('闪光 开') >= 0 &&
      lastCardInfo.aiText.indexOf('不能关闭闪光') >= 0 && lastCardInfo.aiText.indexOf('已改为强制闪光') >= 0 && lastCardInfo.aiText.indexOf('常规（•）') >= 0 &&
      lastCardInfo.aiNotes === 1 && lastCardInfo.height === 1440 + 1248 + 22 + lastCardInfo.aiHeight &&
      $('cardImg').naturalHeight === lastCardInfo.height,
      lastCardInfo ? lastCardInfo.aiText.replace(/\n/g, ' | ').slice(0, 220) : 'none');
    hideParamCard();
    // 页面内结果区：同一份脏 JSON 走完整手动请求，验证 DOM 分段渲染与无代码外露
    localStorage.setItem('mini99_ai_cfg', JSON.stringify({ provider: 'deepseek', base: AI_PROVIDERS.deepseek.base, model: AI_PROVIDERS.deepseek.model, key: 'test-key', vision: false }));
    window.__lastAi = null; $('aiAsk').click(); await sleep(150);
    var ldirty = window.__lastAi;
    window.Mini99_onAiResponse(ldirty.id, 200, JSON.stringify({ choices: [{ message: { content: dirtyRaw } }] }));
    await sleep(100);
    t('2.0.41 页面：脏 JSON 被整理成分段建议 + 参数格 + 提醒列表，结果区没有代码/键名',
      $('aiResult').style.display !== 'none' && $('aiOpinion').textContent.indexOf('模特说"别动"') >= 0 &&
      $('aiOpinion').querySelectorAll('.aiPara').length >= 3 && $('aiPills').querySelectorAll('.aiPill').length === 5 &&
      $('aiComboWrap').style.display !== 'none' && $('aiCombo').querySelectorAll('.aiParam').length === 7 &&
      $('aiWarnWrap').style.display !== 'none' && $('aiWarn').querySelectorAll('.aiNotes li').length === 4 &&
      !/\{|\}|"scene"|"recommend"|"advice"/.test($('aiResult').textContent) &&
      $('aiApply').style.display !== 'none',
      $('aiOpinion').textContent.slice(0, 80));
    // 完全修不回来的 JSON：只显示友好提示，绝不把源码原样倒给用户
    window.__lastAi = null; $('aiAsk').click(); await sleep(150);
    var lbad = window.__lastAi;
    window.Mini99_onAiResponse(lbad.id, 200, JSON.stringify({ choices: [{ message: { content: '{"foo":[1,,,,' } }] }));
    await sleep(100);
    t('2.0.41 页面：无法解析的 JSON 只显示格式提示与重试说明，不外露源码',
      $('aiResult').style.display !== 'none' && $('aiResult').textContent.indexOf('{') < 0 && $('aiResult').textContent.indexOf('"foo"') < 0 &&
      $('aiOpinion').textContent.indexOf('格式不完整') >= 0 && $('aiOpinion').textContent.indexOf('重试') >= 0 &&
      $('aiApply').style.display === 'none' && $('aiWarn').textContent.indexOf('可重试') >= 0,
      $('aiOpinion').textContent.slice(0, 80));
    var badSt = aiCardStateFromResult({ ok: true, obj: null, raw: '{"foo":[1,,,,' }, { short: 'DeepSeek' });
    var badOk = await showParamCard(window.__fakeCardFrame, badSt);
    for (var bw = 0; bw < 40 && !($('cardImg').complete && $('cardImg').naturalHeight === lastCardInfo.height); bw++) await sleep(25);
    t('2.0.41 卡片：坏 JSON 也只显示可读提示，图片内不含源码',
      badOk === true && lastCardInfo.aiText.indexOf('{') < 0 && lastCardInfo.aiText.indexOf('"foo"') < 0 &&
      lastCardInfo.aiText.indexOf('格式不完整') >= 0 && lastCardInfo.aiText.indexOf('重试') >= 0 &&
      $('cardImg').naturalHeight === lastCardInfo.height,
      lastCardInfo ? lastCardInfo.aiText.slice(0, 80) : 'none');
    hideParamCard();
    // 留一张「带截图 + AI 建议」的卡片在 DOM dump 里（--dump-dom 可导出，便于人工查看 / 当预览图）
    // 2.0.42：预览改成 B 门 + WT 的真实可用组合：补偿必须为 0（常规），闪光才是「关」
    setModel('mini99'); setDist(1.2); setEV(3.9);
    $('filterChips').querySelector('[data-filter="WT"]').click();
    var previewObj = { scene: '静物', subject: '意式咖啡机（Rocket Espresso Appartamento）局部特写：木质冲煮手柄、不锈钢机身与玻璃杯', weather: '室内环境光', light: '顶部漫射光，方向不明确', color: '中性偏冷，金属略偏青灰',
      issues: ['实测 EV 低于 mini 99 自动测光下限 LV 5.0；B 门约 1.4s 曝光，手持极易抖糊，必须上三脚架或放在稳固台面', 'B 门模式下 FLASH 默认先显示强制闪光图标，只会在强制闪光与红眼消除之间切换；只有曝光补偿在「常规（•）」时才可设关闭闪光', '主体是抛光不锈钢与镀铬镜面，直闪容易打出热点；若改成 D/L 档提亮或压暗，关闭闪光将不可用'],
      advice: '这是低照度室内静物，建议用 B 门慢曝光：把相机放稳，按住快门约 1.4 秒再松开。\n关键前提：曝光补偿转盘必须放在「常规（•）」，FLASH 才能切到「关闭闪光」。如果补偿在 D−/D/L/L+ 档，FLASH 只会在强制闪光和红眼消除之间切换，无法关闪。\n滤镜保留 WT 暖调也可以；若想让金属反光更可控，可回到常规滤镜，并避开正对镜面的直返高光。',
      recommend: { ev: 3.9, comp: '0', mode: 'B 门', flash: '关', filter: 'WT', distance_m: 1.2, shutter: '1.4s' },
      warnings: ['B 门按住最长 10 秒，不可用定时拍摄、不可选自动闪光', '慢门曝光期间不要移动相机；按快门后停留 2–3 秒再移动'] };
    await showParamCard(window.__fakeCardFrame, aiCardStateFromResult({ ok: true, obj: previewObj, raw: JSON.stringify(previewObj) }, { short: 'DeepSeek' }));
    // ---- 无脚本错误 ----
    t('无脚本错误', (window.__errors || []).length === 0, (window.__errors || []).join(' | '));
    t('无未处理 Promise 拒绝', (window.__rejections || []).length === 0, (window.__rejections || []).join(' | '));
    t('无 console.error', (window.__consoleErrors || []).length === 0, (window.__consoleErrors || []).join(' | '));
  } catch (e) {
    t('断言脚本未抛错', false, String((e && e.stack) || e));
  }
  finish();
})();
</script>
"""

MIGRATED_BODY = COMMON_BODY_TOP + r"""
  try {
    var rotSel = $('meterRotSel');
    t('已迁移用户的方向设置保留 90', rotSel.value === '90', rotSel.value);
    t('v2=1 时不再重置 v1', localStorage.getItem('mini99_meter_rot_v1') === '90', localStorage.getItem('mini99_meter_rot_v1'));
    t('方向 90 下发原生', callsOf('setMeterRotation').some(function (c) { return String(c.a[0]) === '90'; }));
    t('镜像设置保留并下发', $('meterMirror').checked === true &&
      callsOf('setMeterMirror').some(function (c) { return c.a[0] === true; }));
    t('机型设置保留 wide400', $('modelSel').value === 'wide400' && document.title.indexOf('WIDE 400') >= 0,
      $('modelSel').value + ' | ' + document.title);
    t('恢复 wide400 取景框 62:99',
      (getComputedStyle(document.documentElement).getPropertyValue('--frame-ar') || '').trim().replace(/\s/g, '') === '62/99');
    t('14 个机型可选', $('modelSel').querySelectorAll('option').length === 14);
    t('无未知桥调用', !calls().some(function (c) { return c.unknown; }));
    t('2.0.39 AI 配置折叠状态跨启动保留（mini99_ai_fold=1）',
      $('aiCfgBody').classList.contains('folded') && $('aiFoldBtn').getAttribute('aria-expanded') === 'false' &&
      $('aiFoldBtn').textContent.indexOf('展开') >= 0, $('aiFoldBtn').textContent);
    t('无脚本错误', (window.__errors || []).length === 0, (window.__errors || []).join(' | '));
    t('无未处理 Promise 拒绝', (window.__rejections || []).length === 0, (window.__rejections || []).join(' | '));
  } catch (e) {
    t('断言脚本未抛错', false, String((e && e.stack) || e));
  }
  finish();
})();
</script>
"""

WEBCAM_BODY = COMMON_BODY_TOP + r"""
  function setFd(v) {
    var ss = window.__streams || [];
    for (var i = 0; i < ss.length; i++) {
      var tr = ss[i].getVideoTracks()[0];
      if (tr) tr.__fd = v;
    }
  }
  try {
    t('浏览器环境无原生桥', typeof window.Mini99Native === 'undefined');
    // ---- 1.0.9 无原生桥：自动测光走相机 readEV ----
    window.__camCfg.caps = {};
    window.__camCfg.settings = { iso: 800, exposureTime: 0.01 };
    var autoSw = $('autoSwitch');
    autoSw.checked = true; autoSw.dispatchEvent(new Event('change'));
    await sleep(800);
    t('无原生桥时自动测光走相机', $('meterstatus').classList.contains('on'), $('meterstatus').className);
    t('相机测光得到 EV', $('meterEV').textContent !== '—' && $('evVal').textContent !== '12.0',
      $('meterEV').textContent + ' / ' + $('evVal').textContent);
    autoSw.checked = false; autoSw.dispatchEvent(new Event('change'));
    t('关闭自动测光后状态行隐藏', !$('meterstatus').classList.contains('on'));
    // ---- 1.0.2 自动测距拿不到 focusDistance：立即回退，不锁死 ----
    window.__camCfg.caps = {};
    window.__camCfg.settings = {};
    var distSw = $('distSwitch');
    distSw.checked = true; distSw.dispatchEvent(new Event('change'));
    await sleep(150);
    t('无 focusDistance 立即回退手动', distSw.checked === false && !autoSw.checked);
    t('说明原因并保留状态行结构',
      $('camstatus').textContent.indexOf('自动测距不可用') >= 0 && !!$('fdVal') && !!$('distTag'));
    // ---- 自动测距三档（近/中） ----
    window.__camCfg.caps = { focusDistance: {} };
    window.__camCfg.settings = {};
    window.__streams.length = 0;
    distSw.checked = true; distSw.dispatchEvent(new Event('change'));
    await sleep(150);
    t('有 focusDistance 进入自动测距', distSw.checked === true && $('camstatus').textContent.indexOf('对准主体') >= 0,
      $('camstatus').textContent);
    // 默认校准 cal={near:0.30, far:0.80}：<=0.30 → 近(0.4m)，0.30~0.80 → 中(1.2m)，>=0.80 → 远(5.0m)
    setFd(0.2);
    await sleep(600);
    t('0.2m 判为近档', $('distTag').textContent.indexOf('自动检测：近') >= 0 && $('focusVal').textContent === '微距/自拍',
      $('distTag').textContent + ' | ' + $('focusVal').textContent);
    setFd(0.5);
    await sleep(600);
    t('0.5m 判为中档', $('distTag').textContent.indexOf('自动检测：中') >= 0 && $('focusVal').textContent === '标准',
      $('distTag').textContent + ' | ' + $('focusVal').textContent);
    t('距离写入推荐', $('heroGeo').textContent.indexOf('1.2 m') >= 0, $('heroGeo').textContent);
    setFd(2.0);
    await sleep(600);
    t('2.0m 判为远档', $('distTag').textContent.indexOf('自动检测：远') >= 0 && $('focusVal').textContent === '风景',
      $('distTag').textContent + ' | ' + $('focusVal').textContent);
    t('远档距离 5.0m', $('heroGeo').textContent.indexOf('5.0 m') >= 0, $('heroGeo').textContent);
    distSw.checked = false; distSw.dispatchEvent(new Event('change'));
    // ---- 1.0.2 3.2s 无数据自动退回手动并提示 ----
    window.__camCfg.caps = { focusDistance: {} };
    window.__camCfg.settings = {};
    window.__streams.length = 0;
    distSw.checked = true; distSw.dispatchEvent(new Event('change'));
    await sleep(150);
    t('进入自动测距等待读数', distSw.checked === true);
    await sleep(3700);
    t('3.2s 无数据自动退回手动', distSw.checked === false && $('camstatus').textContent.indexOf('自动测距不可用') >= 0,
      $('camstatus').textContent.slice(0, 40));
    // ---- 1.0.7 一键自动网页扫描全流程 ----
    window.__camCfg.caps = { focusDistance: {} };
    window.__camCfg.settings = { iso: 800, exposureTime: 0.01 };
    window.__streams.length = 0;
    var all = $('autoAllSwitch');
    all.checked = true; all.dispatchEvent(new Event('change'));
    await sleep(120);
    setFd(1.2);
    t('一键自动进入扫描', $('autoScan').classList.contains('on') && autoSw.checked && distSw.checked);
    await sleep(3500);
    t('2.0.37 网页扫描结束自动生成参数卡片（浏览器兜底）',
      $('cardModal').classList.contains('on') && $('cardImg').src.indexOf('data:image/png;base64,') === 0 &&
      !!lastCardInfo && lastCardInfo.ev.length > 0,
      $('cardImg').src.slice(0, 24) + ' ' + JSON.stringify(lastCardInfo).slice(0, 80));
    t('2.0.38 网页兜底卡片也带测光画面截图',
      !!lastCardInfo && lastCardInfo.shot === true && String(lastCardFrame).indexOf('data:image/') === 0 &&
      $('cardImg').naturalWidth === 1080 && $('cardImg').naturalHeight === 1440 + 936,
      'shot=' + (lastCardInfo && lastCardInfo.shot) + ' img=' + $('cardImg').naturalWidth + 'x' + $('cardImg').naturalHeight);
    t('2.0.37 扫描结束已复位（含总开关）',
      !$('scanResult').classList.contains('on') && !$('autoScan').classList.contains('on') &&
      !all.checked && !autoSw.checked && !distSw.checked,
      [all.checked, autoSw.checked, distSw.checked].join(','));
    t('2.0.37 卡片内容与当前推荐一致',
      lastCardInfo.mode === recommend(ev, curDist()).mode && lastCardInfo.shutter === recommend(ev, curDist()).shutter &&
      lastCardInfo.distance === curDist().toFixed(1) + ' m' && lastCardInfo.tip === recommend(ev, curDist()).tip);
    $('cardSave').click();
    await sleep(60);
    t('2.0.37 浏览器保存退回 <a download> 并提示文件名',
      (window.__downloads || []).length === 1 && /^instax-.*\.png$/.test(window.__downloads[0].download) &&
      window.__downloads[0].href.indexOf('data:image/png;base64,') === 0 && window.__downloads[0].href === cardUrl &&
      $('cardStatus').textContent.indexOf('已开始下载') >= 0 && $('cardStatus').textContent.indexOf('instax-') >= 0 &&
      $('cardStatus').textContent.indexOf('.png') >= 0,
      $('cardStatus').textContent + ' | downloads=' + (window.__downloads || []).length);
    await sleep(1400);
    t('2.0.37 浏览器保存后自动关闭卡片', !$('cardModal').classList.contains('on'));
    t('无脚本错误', (window.__errors || []).length === 0, (window.__errors || []).join(' | '));
    t('无未处理 Promise 拒绝', (window.__rejections || []).length === 0, (window.__rejections || []).join(' | '));
    t('无 console.error', (window.__consoleErrors || []).length === 0, (window.__consoleErrors || []).join(' | '));
  } catch (e) {
    t('断言脚本未抛错', false, String((e && e.stack) || e));
  }
  finish();
})();
</script>
"""

SCENARIOS = [
    ("fresh", COMMON_HEAD + NATIVE_HEAD, FRESH_BODY, 24000),
    ("migrated", COMMON_HEAD + MIGRATED_HEAD, MIGRATED_BODY, 6000),
    ("webcam", COMMON_HEAD + WEBCAM_HEAD, WEBCAM_BODY, 16000),
]


def build_html(name, head, body):
    page = open(SRC, encoding="utf-8").read()
    if "</head>" not in page or "</body>" not in page:
        raise SystemExit("index.html 缺少 </head> 或 </body>")
    page = page.replace("</head>", head + "</head>", 1)
    page = page.replace("</body>", body + "</body>", 1)
    out = os.path.join(HERE, "_selftest-%s.html" % name)
    open(out, "w", encoding="utf-8", newline="\n").write(page)
    return out


def run_scenario(name, head, body, budget):
    out_html = build_html(name, head, body)
    profile = os.path.join(tempfile.gettempdir(), "dsh-chrome-selftest-" + name)
    shutil.rmtree(profile, ignore_errors=True)
    url = "file:///" + out_html.replace("\\", "/")
    cmd = [
        CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--disable-breakpad",
        "--autoplay-policy=no-user-gesture-required",
        "--no-first-run", "--user-data-dir=" + profile, "--window-size=430,932",
        "--virtual-time-budget=%d" % budget, "--dump-dom", url,
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=180)
    dump = proc.stdout.decode("utf-8", "replace")
    open(os.path.join(HERE, "dump-%s.html" % name), "w", encoding="utf-8").write(dump)
    m = re.search(r'<pre id="selftest"[^>]*>(.*?)</pre>', dump, re.S)
    text = html_mod.unescape(m.group(1)) if m else "NO SELFTEST BLOCK (chrome exit %s)" % proc.returncode
    shutil.rmtree(profile, ignore_errors=True)
    print("== scenario %s (chrome exit %s) ==" % (name, proc.returncode))
    print(text)
    return ("ALL PASS" in text) and ("FAILED" not in text)


def run():
    ok = True
    for name, head, body, budget in SCENARIOS:
        passed = run_scenario(name, head, body, budget)
        ok = ok and passed
    # 汇总每个场景的 <pre> 结果
    summary = []
    total = 0
    for name, _, _, _ in SCENARIOS:
        dump = open(os.path.join(HERE, "dump-%s.html" % name), encoding="utf-8").read()
        m = re.search(r'<pre id="selftest"[^>]*>(.*?)</pre>', dump, re.S)
        text = html_mod.unescape(m.group(1)) if m else "NO SELFTEST BLOCK"
        summary.append("## %s\n%s" % (name, text))
        mm = re.search(r'ALL PASS \((\d+)\)', text)
        if mm:
            total += int(mm.group(1))
    result_text = "\n\n".join(summary) + ("\n\nTOTAL ALL PASS (%d)" % total if ok else "\n\nHAS FAILURES")
    open(RESULT, "w", encoding="utf-8").write(result_text)
    print("result:", RESULT)
    if not ok:
        sys.exit(1)
    print("TOTAL ALL PASS (%d)" % total)


if __name__ == "__main__":
    run()
