/**
 * dsh-hotkey-screenshot — browser half.
 *
 * Adds one page to the Settings dialog (`settings.section`): 截图 / Screenshot.
 * The page shows whether the Python capture daemon is up, and lets the person
 * record a new global hotkey. The recorded value is written through the shell's
 * own `configForms` service, so it lands in the profile's cordis.patch.yml and
 * is picked up live by the host half's watchdog (volatile `hotkey`).
 *
 * While recording, the daemon's global listener is suspended through the
 * host route /dsh-hotkey-screenshot/hotkey/suspend, otherwise pressing the old combo
 * would start a capture on top of the settings dialog. The host restores the
 * listener automatically after 60 s if the page disappears mid-recording.
 */
window.__ModuleLoader__.load({
  id: 'dsh-hotkey-screenshot',
  factory: function (require) {
    var module = { exports: {} }
    var exports = module.exports

    var React = require('react')
    var h = React.createElement
    var createPortal = null
    try {
      var reactDom = require('react-dom')
      if (reactDom && typeof reactDom.createPortal === 'function') createPortal = reactDom.createPortal
    } catch (e) { createPortal = null }

    var SETTINGS_SLOT = 'settings.section'
    var SETTINGS_ICON_SLOT = 'settings.section.icon'
    var SETTINGS_ENTRY_ID = 'dsh-hotkey-screenshot-settings'
    var SETTINGS_ORDER = 64
    var COMPOSER_SLOT = 'conversation.input.left'
    var COMPOSER_ENTRY_ID = 'dsh-hotkey-screenshot-composer'
    var COMPOSER_ORDER = 26
    // Loader entry id first; the include: spelling is what some desktop
    // profiles use. configForms keys its form by whatever the host serves.
    var NS_CANDIDATES = ['dsh-hotkey-screenshot', 'include:dsh-hotkey-screenshot']
    var STATUS_PATH = '/dsh-hotkey-screenshot/status'
    var SUSPEND_PATH = '/dsh-hotkey-screenshot/hotkey/suspend'
    var CAPTURE_PATH = '/dsh-hotkey-screenshot/capture'
    var DEFAULT_HOTKEY = 'Ctrl+Shift+S'
    var RECORD_TIMEOUT_MS = 20000

    var STRINGS = {
      zh: {
        nav: '截图',
        title: '截图',
        intro: '按下全局快捷键即可框选窗口或区域截图，支持矩形、椭圆、箭头、文字、马赛克标注和撤销/重做。',
        hotkeyGroup: '全局快捷键',
        current: '当前生效',
        configured: '已保存配置',
        recording: '正在录制…',
        record: '录制新快捷键',
        recordingHint: '请按下新的组合键（至少一个修饰键 + 一个主键），Esc 取消',
        save: '保存',
        cancel: '取消',
        reset: '恢复默认',
        defaultLabel: '默认',
        saving: '正在保存…',
        saved: '已保存，新快捷键立即生效。',
        saveFailed: '保存失败，快捷键未更改。',
        resetDone: '已恢复默认快捷键。',
        resetFailed: '恢复默认失败，请重试。',
        suspended: '录制期间已暂停全局热键，保存后自动恢复。',
        suspendFailed: '无法暂停全局热键监听，按下旧快捷键可能会直接唤起截图。',
        invalid: '至少需要包含一个修饰键（Ctrl / Alt / Shift / Win）和一个主键。',
        loading: '正在读取配置…',
        unavailable: '当前宿主没有提供可编辑的配置表单，暂时无法修改快捷键。',
        serviceRunning: '截图服务运行中',
        serviceStopped: '截图服务未运行',
        serviceStarting: '保存后会由 DSH 自动拉起截图服务。',
        version: '版本',
        hint: '保存后立即生效并写入配置，重启 DSH 后仍保留。旧快捷键同时失效。',
        checkFailed: '状态检查失败',
        pasteGroup: '粘贴到 DSH',
        pasteLabel: '确认截图后自动粘贴到输入框',
        pasteHint: '开启后，完成截图会把标注结果写入剪贴板并自动粘贴到当前 DSH 会话的输入框附件位；也可在截图工具栏点击「贴到 DSH」按钮手动粘贴。会覆盖系统剪贴板图片并切换窗口焦点。',
        pasteSaved: '已保存，自动粘贴设置立即生效。',
        pasteSaveFailed: '保存失败，自动粘贴设置未更改。',
        composerLabel: '截图',
        composerTip: '打开截图工具，框选、标注并确认',
        composerMenu: '截图选项',
        composerAutoPaste: '自动加入输入框',
        composerAutoPasteHint: '截图完成后自动粘贴到当前输入框附件位',
        composerBusy: '截图服务启动中…',
        composerFailed: '无法唤起截图，请检查截图服务是否运行。',
        composerSaveFailed: '设置保存失败，请稍后重试。',
      },
      en: {
        nav: 'Screenshot',
        title: 'Screenshot',
        intro: 'Press the global hotkey to capture a window or region. Annotate with rectangles, ellipses, arrows, text or mosaics, and undo or redo.',
        hotkeyGroup: 'Global hotkey',
        current: 'Active',
        configured: 'Saved',
        recording: 'Recording…',
        record: 'Record new hotkey',
        recordingHint: 'Press the new combination (at least one modifier + one key), Esc to cancel',
        save: 'Save',
        cancel: 'Cancel',
        reset: 'Restore default',
        defaultLabel: 'default',
        saving: 'Saving…',
        saved: 'Saved. The new hotkey is active now.',
        saveFailed: 'Save failed. The hotkey was not changed.',
        resetDone: 'Default hotkey restored.',
        resetFailed: 'Could not restore the default. Please try again.',
        suspended: 'The global hotkey is paused while recording and resumes after saving.',
        suspendFailed: 'Could not pause the global listener; pressing the old hotkey may start a capture.',
        invalid: 'Use at least one modifier (Ctrl / Alt / Shift / Win) and one main key.',
        loading: 'Reading configuration…',
        unavailable: 'This host does not expose an editable configuration form, so the hotkey cannot be changed here.',
        serviceRunning: 'Capture service running',
        serviceStopped: 'Capture service not running',
        serviceStarting: 'DSH will start the capture service after saving.',
        version: 'Version',
        hint: 'Takes effect immediately and is saved across DSH restarts. The old hotkey stops working.',
        checkFailed: 'Status check failed',
        pasteGroup: 'Paste into DSH',
        pasteLabel: 'Auto-paste confirmed screenshots into the composer',
        pasteHint: 'When enabled, confirming a capture copies the annotated image to the clipboard and pastes it into the current DSH composer attachment rail. You can also click the "Paste to DSH" button on the capture toolbar. This overwrites the clipboard image and switches window focus.',
        pasteSaved: 'Saved. Auto-paste is active now.',
        pasteSaveFailed: 'Save failed. Auto-paste was not changed.',
        composerLabel: 'Screenshot',
        composerTip: 'Open the screenshot tool to capture and annotate',
        composerMenu: 'Screenshot options',
        composerAutoPaste: 'Auto-add to composer',
        composerAutoPasteHint: 'Paste the confirmed screenshot into this composer automatically',
        composerBusy: 'Starting capture service…',
        composerFailed: 'Could not start capture. Check that the capture service is running.',
        composerSaveFailed: 'Could not save the setting. Please try again.',
      },
    }

    function hostLang(ctx) {
      try {
        var service = ctx.get && ctx.get('locale')
        if (service && typeof service.getLocale === 'function') {
          var snap = service.getLocale()
          if (snap && typeof snap.active === 'string' && snap.active) return snap.active
        }
      } catch (e) { /* optional service */ }
      try {
        var lang = (typeof navigator !== 'undefined' && navigator.language) || 'zh'
        return lang
      } catch (e) { return 'zh' }
    }

    function copyFor(ctx) {
      var lang = hostLang(ctx)
      return /^zh/i.test(lang) ? STRINGS.zh : STRINGS.en
    }

    /** ConfigFormController snapshot values keep volatile fields as {get()} refs. */
    function unwrap(value) {
      if (value && typeof value === 'object' && typeof value.get === 'function') {
        try { return value.get() } catch (e) { return undefined }
      }
      return value
    }

    function normalize(key) {
      return typeof key === 'string' && key ? key : undefined
    }

    /** KeyboardEvent -> DSH hotkey string ("Ctrl+Shift+S"); undefined until a main key is pressed. */
    function comboFromEvent(e) {
      var mods = []
      if (e.ctrlKey) mods.push('Ctrl')
      if (e.altKey) mods.push('Alt')
      if (e.shiftKey) mods.push('Shift')
      if (e.metaKey) mods.push('Win')
      if (mods.length === 0) return { mods: mods, combo: undefined }
      var code = e.code || ''
      var main
      var m = /^Key([A-Z])$/.exec(code)
      if (m) main = m[1]
      if (!main) { m = /^Digit([0-9])$/.exec(code); if (m) main = m[1] }
      if (!main && /^F([1-9]|1[0-9]|2[0-4])$/.test(code)) main = code
      if (!main) {
        var byCode = { Space: 'Space', Enter: 'Enter', Tab: 'Tab', Backspace: 'Backspace' }
        if (byCode[code]) main = byCode[code]
      }
      if (!main) {
        var k = e.key || ''
        if (k.length === 1 && /[a-z]/i.test(k)) main = k.toUpperCase()
        else if (k.length === 1 && /[0-9]/.test(k)) main = k
      }
      if (!main) return { mods: mods, combo: undefined }
      return { mods: mods, combo: mods.concat([main]).join('+') }
    }

    function modifiersOf(e) {
      var mods = []
      if (e.ctrlKey) mods.push('Ctrl')
      if (e.altKey) mods.push('Alt')
      if (e.shiftKey) mods.push('Shift')
      if (e.metaKey) mods.push('Win')
      return mods
    }

    function api(fetchImpl, path, options) {
      return fetch(path, Object.assign({ credentials: 'same-origin', cache: 'no-store' }, options || {})).then(function (res) {
        return res.json().catch(function () { return {} }).then(function (body) {
          return { status: res.status, ok: res.ok, body: body }
        })
      })
    }

    /** One keycap-looking token, or a placeholder dash. */
    function comboNode(value, missing) {
      if (!value) return h('span', { className: 'dshs-empty' }, missing || '—')
      var parts = String(value).split('+')
      var children = []
      for (var i = 0; i < parts.length; i++) {
        if (i > 0) children.push(h('span', { key: 'plus' + i, className: 'dshs-plus' }, '+'))
        children.push(h('kbd', { key: 'k' + i, className: 'dshs-kbd' }, parts[i]))
      }
      return h('span', { className: 'dshs-combo' }, children)
    }

    function Icon(props) {
      var size = props && typeof props.size === 'number' ? props.size : 16
      return h('svg', {
        xmlns: 'http://www.w3.org/2000/svg', viewBox: '0 0 16 16', width: size, height: size,
        fill: 'none', stroke: 'currentColor', strokeWidth: 1.35, strokeLinecap: 'round', strokeLinejoin: 'round',
        'aria-hidden': 'true', focusable: 'false',
      },
      h('path', { d: 'M2 5.4V3.8c0-1 .8-1.8 1.8-1.8h1.6M10.6 2h1.6c1 0 1.8.8 1.8 1.8v1.6M14 10.6v1.6c0 1-.8 1.8-1.8 1.8h-1.6M5.4 14H3.8c-1 0-1.8-.8-1.8-1.8v-1.6' }),
      h('rect', { x: 4.6, y: 4.9, width: 6.8, height: 5.2, rx: 1 }),
      h('circle', { cx: 8, cy: 7.5, r: 1.3 }))
    }

    function SettingsNavIcon(props) {
      return Icon(props || {})
    }

    function SettingsPage(props) {
      var ctx = props.ctx
      var t = copyFor(ctx)
      var _form = React.useState(null)
      var form = _form[0]
      var setForm = _form[1]
      var _snap = React.useState(null)
      var snap = _snap[0]
      var setSnap = _snap[1]
      var _status = React.useState(null)
      var status = _status[0]
      var setStatus = _status[1]
      var _recording = React.useState(false)
      var recording = _recording[0]
      var setRecording = _recording[1]
      var _preview = React.useState('')
      var preview = _preview[0]
      var setPreview = _preview[1]
      var _busy = React.useState('')
      var busy = _busy[0]
      var setBusy = _busy[1]
      var _notice = React.useState(null)
      var notice = _notice[0]
      var setNotice = _notice[1]
      var recRef = React.useRef(null)
      var busyRef = React.useRef(null)
      var saveRef = React.useRef(null)
      busyRef.current = busy
      var mounted = React.useRef(true)

      // --- bind the config form served for this plugin's namespace -----------
      React.useEffect(function () {
        var disposed = false
        var offBinding
        var offForm
        function attach(f) {
          if (offForm) { try { offForm() } catch (e) {} offForm = undefined }
          if (!f || disposed) return
          var apply = function () { if (!disposed) setSnap(f.getSnapshot()) }
          offForm = f.subscribe(apply)
          apply()
        }
        function bind() {
          var forms = ctx.get && ctx.get('configForms')
          if (!forms || typeof forms.whileServed !== 'function') return false
          offBinding = forms.whileServed(NS_CANDIDATES, function (served) {
            var ns = NS_CANDIDATES.find(function (c) { return served.has(c) })
            if (ns === undefined) ns = Array.from(served).find(function (c) { return /screenshot/i.test(c) })
            if (ns === undefined) return undefined
            var f = forms.get(ns)
            setForm(f)
            attach(f)
            return function () { attach(null); if (!disposed) setForm(null) }
          })
          return true
        }
        var retries = 0
        var timer
        if (!bind()) {
          timer = setInterval(function () {
            retries += 1
            if (disposed || retries > 40) { clearInterval(timer); return }
            if (bind()) clearInterval(timer)
          }, 250)
        }
        return function () {
          disposed = true
          if (timer) clearInterval(timer)
          if (offBinding) { try { offBinding() } catch (e) {} }
          if (offForm) { try { offForm() } catch (e) {} }
        }
      }, [ctx])

      // --- poll the host status route ---------------------------------------
      var refresh = React.useCallback(function () {
        return api(fetch, STATUS_PATH, { method: 'GET' }).then(function (r) {
          if (mounted.current) {
            if (r.body && typeof r.body === 'object' && 'running' in r.body) setStatus(r.body)
            else if (r.status === 404) setStatus({ ok: false, running: false, unavailable: true })
          }
          return r
        }).catch(function () {
          if (mounted.current) setStatus({ ok: false, running: false, error: true })
          return null
        })
      }, [])

      React.useEffect(function () {
        mounted.current = true
        refresh()
        var poll = setInterval(refresh, 4000)
        return function () {
          mounted.current = false
          clearInterval(poll)
        }
      }, [refresh])

      // --- leave recording state safely ---------------------------------------
      var resumeHotkey = React.useCallback(function () {
        return api(fetch, SUSPEND_PATH, {
          method: 'POST', headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ suspended: false }),
        }).catch(function () { return null })
      }, [])

      var stopRecording = React.useCallback(function (resume) {
        if (recRef.current) {
          clearTimeout(recRef.current.timer)
          if (recRef.current.keydown) window.removeEventListener('keydown', recRef.current.keydown, true)
          if (recRef.current.keyup) window.removeEventListener('keyup', recRef.current.keyup, true)
          recRef.current = null
        }
        setRecording(false)
        setPreview('')
        if (resume !== false) resumeHotkey().then(function () { refresh() }).catch(function () {})
      }, [resumeHotkey, refresh])

      React.useEffect(function () {
        return function () {
          if (recRef.current) {
            clearTimeout(recRef.current.timer)
            if (recRef.current.keydown) window.removeEventListener('keydown', recRef.current.keydown, true)
            if (recRef.current.keyup) window.removeEventListener('keyup', recRef.current.keyup, true)
            recRef.current = null
            // Best-effort resume when the page is left mid-recording.
            try { api(fetch, SUSPEND_PATH, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ suspended: false }) }) } catch (e) {}
          }
        }
      }, [])

      var commit = React.useCallback(function (combo) {
        // Keep the global listener paused until the new value is stored, so
        // releasing the keys of the old combination cannot start a capture.
        stopRecording(false)
        if (!form || !combo) return
        setBusy('save')
        setNotice(null)
        var finish = function () {
          resumeHotkey().then(function () { refresh() }).catch(function () {})
        }
        Promise.resolve(form.set('hotkey', combo)).then(function (ok) {
          if (!mounted.current) return
          setBusy('')
          if (ok) {
            setNotice({ tone: 'ok', text: t.saved })
            // The host watchdog applies the new hotkey within ~1.5 s.
            setTimeout(function () { refresh() }, 400)
            setTimeout(function () { refresh() }, 2200)
          } else {
            setNotice({ tone: 'error', text: t.saveFailed })
          }
          finish()
        }).catch(function (error) {
          if (!mounted.current) return
          setBusy('')
          setNotice({ tone: 'error', text: t.saveFailed + ' ' + String(error && error.message || error) })
          finish()
        })
      }, [form, refresh, resumeHotkey, stopRecording, t])

      var startRecording = React.useCallback(function () {
        if (recRef.current || busyRef.current) return
        if (!form) return
        setNotice(null)
        setPreview('')
        setBusy('suspend')

        var begin = function () {
          if (!mounted.current) return
          setBusy('')
          setRecording(true)
          var state = { timer: null, keydown: null, keyup: null }
          var onKeyDown = function (e) {
            e.preventDefault()
            e.stopPropagation()
            if (e.key === 'Escape') {
              stopRecording(true)
              setNotice(null)
              return
            }
            if (e.repeat) return
            var result = comboFromEvent(e)
            if (!result.combo) {
              setPreview(result.mods.join('+'))
              return
            }
            setPreview(result.combo)
            commit(result.combo)
          }
          var onKeyUp = function (e) {
            e.preventDefault()
            e.stopPropagation()
            if (!e.ctrlKey && !e.altKey && !e.shiftKey && !e.metaKey) setPreview('')
          }
          state.keydown = onKeyDown
          state.keyup = onKeyUp
          window.addEventListener('keydown', onKeyDown, true)
          window.addEventListener('keyup', onKeyUp, true)
          state.timer = setTimeout(function () { stopRecording(true) }, RECORD_TIMEOUT_MS)
          recRef.current = state
        }

        api(fetch, SUSPEND_PATH, {
          method: 'POST', headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ suspended: true }),
        }).then(function (r) {
          if (!mounted.current) return
          if (!r || !r.ok) setNotice({ tone: 'warn', text: t.suspendFailed })
          begin()
        }).catch(function () {
          if (!mounted.current) return
          setNotice({ tone: 'warn', text: t.suspendFailed })
          begin()
        })
      }, [form, stopRecording, t])

      var restoreDefault = React.useCallback(function () {
        if (!form || busyRef.current) return
        if (recRef.current) stopRecording(true)
        setBusy('reset')
        setNotice(null)
        Promise.resolve(form.unset('hotkey')).then(function (ok) {
          if (!mounted.current) return
          setBusy('')
          if (ok) {
            setNotice({ tone: 'ok', text: t.resetDone })
            setTimeout(function () { refresh() }, 400)
            setTimeout(function () { refresh() }, 2200)
          } else {
            setNotice({ tone: 'error', text: t.resetFailed })
          }
        }).catch(function () {
          if (!mounted.current) return
          setBusy('')
          setNotice({ tone: 'error', text: t.resetFailed })
        })
      }, [form, refresh, stopRecording, t])

      var toggleAutoPaste = React.useCallback(function (enabled) {
        if (!form) return
        setBusy('paste')
        setNotice(null)
        Promise.resolve(form.set('autoPasteToDsh', !!enabled)).then(function (ok) {
          if (!mounted.current) return
          setBusy('')
          if (ok) {
            setNotice({ tone: 'ok', text: t.pasteSaved })
            setTimeout(function () { refresh() }, 400)
            setTimeout(function () { refresh() }, 2200)
          } else {
            setNotice({ tone: 'error', text: t.pasteSaveFailed })
          }
        }).catch(function () {
          if (!mounted.current) return
          setBusy('')
          setNotice({ tone: 'error', text: t.pasteSaveFailed })
        })
      }, [form, refresh, t])

      // --- render ---------------------------------------------------------------
      var statusReady = snap && snap.status === 'ready'
      var value = statusReady ? snap.value : undefined
      var configured = normalize(unwrap(value && value.hotkey))
      var writable = !!(snap && snap.writable)
      var live = status && status.ok ? status : null
      var running = !!(status && status.running)
      var daemonHotkey = live ? normalize(status.hotkey) : undefined
      var savedLabel = configured || t.defaultLabel
      var saving = busy === 'save' || busy === 'reset'
      var pasteEnabled = statusReady && value && value.autoPasteToDsh !== undefined
        ? !!unwrap(value.autoPasteToDsh)
        : !!(status && status.autoPasteToDsh)

      var noticeNode = null
      if (notice) noticeNode = h('p', { className: 'dshs-notice dshs-notice--' + notice.tone, role: notice.tone === 'error' ? 'alert' : 'status' }, notice.text)

      var body
      if (!snap || snap.status === 'loading') {
        body = h('p', { className: 'dshs-note' }, t.loading)
      } else if (snap.status === 'unavailable') {
        body = h('p', { className: 'dshs-note' }, t.unavailable)
      } else {
        body = h(React.Fragment, null,
          h('div', { className: 'dshs-card' },
            h('div', { className: 'dshs-row' },
              h('div', { className: 'dshs-rowHead' }, h('span', { className: 'dshs-rowLabel' }, t.current)),
              h('div', { className: 'dshs-rowValue' },
                h('span', { className: 'dshs-dot' + (running && daemonHotkey ? ' dshs-dot--on' : '') }),
                h('span', { className: 'dshs-state' }, running ? t.serviceRunning : t.serviceStopped),
                running && daemonHotkey ? comboNode(daemonHotkey) : null)),
            h('div', { className: 'dshs-row' },
              h('div', { className: 'dshs-rowHead' }, h('span', { className: 'dshs-rowLabel' }, t.configured)),
              h('div', { className: 'dshs-rowValue' }, comboNode(savedLabel), configured && configured === DEFAULT_HOTKEY ? h('span', { className: 'dshs-tag' }, t.defaultLabel) : null)),
            h('div', { className: 'dshs-actions' },
              recording
                ? h(React.Fragment, null,
                  h('span', { className: 'dshs-recording', role: 'status' },
                    h('span', { className: 'dshs-rec-dot' }),
                    h('span', null, t.recording),
                    preview ? h('span', { className: 'dshs-recPreview' }, preview) : null),
                  h('button', { type: 'button', className: 'dshs-btn dshs-btn--quiet', onClick: function () { stopRecording(true) } }, t.cancel))
                : h(React.Fragment, null,
                  h('button', {
                    type: 'button', className: 'dshs-btn', disabled: !writable || !form || saving || busy === 'suspend',
                    onClick: startRecording,
                  }, busy === 'suspend' ? t.recording : (busy === 'save' ? t.saving : t.record)),
                  h('button', {
                    type: 'button', className: 'dshs-btn dshs-btn--quiet',
                    disabled: !writable || !form || saving || busy === 'suspend' || configured === undefined,
                    onClick: restoreDefault,
                  }, t.reset))),
          ),
          h('p', { className: 'dshs-note' }, recording ? t.recordingHint : t.hint),
          noticeNode,
          status && !running ? h('p', { className: 'dshs-note' }, t.serviceStarting) : null)
      }

      return h('section', { className: 'dshs-set', 'aria-label': t.title },
        h('h1', { className: 'dshs-title' }, t.title),
        h('p', { className: 'dshs-intro' }, t.intro),
        h('div', { className: 'dshs-group' },
          h('h2', { className: 'dshs-groupTitle' }, t.hotkeyGroup),
          body),
        h('div', { className: 'dshs-group' },
          h('h2', { className: 'dshs-groupTitle' }, t.pasteGroup),
          h('div', { className: 'dshs-card' },
            h('label', { className: 'dshs-row' },
              h('span', { className: 'dshs-rowHead' }, h('span', { className: 'dshs-rowLabel' }, t.pasteLabel)),
              h('span', { className: 'dshs-rowValue' },
                h('input', {
                  type: 'checkbox', className: 'dshs-toggle',
                  checked: pasteEnabled, disabled: !writable || !form || busy === 'paste',
                  onChange: function (e) { toggleAutoPaste(e.target.checked) },
                }))),
            h('p', { className: 'dshs-note' }, t.pasteHint))),
        status && live && live.version ? h('p', { className: 'dshs-foot' }, t.version + ' ' + live.version) : null)
    }

    var CSS = [
      '.dshs-set{display:flex;flex-direction:column;gap:24px;max-width:720px;min-width:0;color:var(--dsw-alias-label-primary);font-size:13px;line-height:1.55;padding:8px 0}',
      '.dshs-title{margin:0;font-size:18px;font-weight:500;line-height:28px}',
      '.dshs-intro{margin:-12px 0 0;color:var(--dsw-alias-label-secondary);font-size:13px}',
      '.dshs-group{display:flex;flex-direction:column;gap:10px}',
      '.dshs-groupTitle{margin:0;font-size:13px;font-weight:500;line-height:22px}',
      '.dshs-card{border:.5px solid var(--dsw-alias-settings-card-stroke, var(--dsw-alias-border-l1, rgba(127,127,127,.28)));border-radius:var(--dsw-radius-xl, 16px);background:var(--dsw-alias-settings-card-fill, var(--dsw-alias-bg-layer-1, transparent));min-width:0;padding:4px 16px 14px}',
      '.dshs-row{display:flex;align-items:center;justify-content:space-between;gap:16px;min-height:46px;padding:8px 0;border-bottom:1px solid var(--dsw-alias-border-l1);flex-wrap:wrap}',
      '.dshs-rowHead{min-width:0}',
      '.dshs-rowLabel{font-size:13px;color:var(--dsw-alias-label-primary)}',
      '.dshs-rowValue{display:inline-flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}',
      '.dshs-dot{width:6px;height:6px;border-radius:999px;flex:none;background:var(--dsw-alias-state-idle-primary)}',
      '.dshs-dot--on{background:var(--dsw-alias-state-success-primary);box-shadow:0 0 0 3px color-mix(in srgb,var(--dsw-alias-state-success-primary) 22%,transparent)}',
      '.dshs-state{font-size:12px;color:var(--dsw-alias-label-secondary)}',
      '.dshs-combo{display:inline-flex;align-items:center;gap:4px}',
      '.dshs-kbd{display:inline-flex;align-items:center;justify-content:center;min-width:24px;height:24px;padding:0 7px;border-radius:6px;border:1px solid var(--dsw-alias-border-l1);background:var(--dsw-alias-bg-layer-2);font:12px/1 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;color:var(--dsw-alias-label-primary);box-sizing:border-box}',
      '.dshs-plus{color:var(--dsw-alias-label-secondary);font-size:11px}',
      '.dshs-empty{color:var(--dsw-alias-label-secondary);opacity:.75;font-size:12px}',
      '.dshs-tag{display:inline-flex;align-items:center;height:20px;padding:0 8px;border-radius:999px;font-size:11px;color:var(--dsw-alias-label-secondary);background:var(--dsw-alias-bg-layer-2);border:1px solid var(--dsw-alias-border-l1)}',
      '.dshs-actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding-top:14px}',
      /* DSH 的深色主题里 brand-primary 是白色（用作强调描边/图标），不能当主按钮底色配白字。用 label-primary 做底、bg-base 做字，明暗主题都保证对比度。 */
      '.dshs-btn{display:inline-flex;align-items:center;gap:6px;height:30px;padding:0 14px;font:inherit;font-size:12px;font-weight:500;cursor:pointer;border-radius:8px;border:1px solid transparent;background:var(--dsw-alias-label-primary);color:var(--dsw-alias-bg-base);transition:opacity .1s ease,background-color .1s ease}',
      '.dshs-btn:hover:not(:disabled){opacity:.9}',
      '.dshs-btn:active:not(:disabled){transform:translateY(.5px)}',
      '.dshs-btn:focus-visible,.dshs-btn--quiet:focus-visible{outline:2px solid color-mix(in srgb,var(--dsw-alias-brand-primary) 45%,transparent);outline-offset:1px}',
      '.dshs-btn:disabled{opacity:.45;cursor:not-allowed}',
      '.dshs-btn--quiet{background:transparent;color:var(--dsw-alias-label-secondary);box-shadow:inset 0 0 0 1px var(--dsw-alias-border-l1)}',
      '.dshs-btn--quiet:hover:not(:disabled){color:var(--dsw-alias-label-primary);background:color-mix(in srgb,var(--dsw-alias-label-primary) 8%,transparent);opacity:1}',
      '.dshs-recording{display:inline-flex;align-items:center;gap:8px;height:30px;padding:0 12px;border-radius:8px;font-size:12px;color:var(--dsw-alias-label-primary);background:var(--dsw-alias-bg-layer-2);border:1px solid var(--dsw-alias-brand-primary)}',
      '.dshs-rec-dot{width:7px;height:7px;border-radius:999px;background:var(--dsw-alias-state-error-primary);animation:dshs-pulse 1s ease-in-out infinite}',
      '.dshs-recPreview{font:12px/1 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;color:var(--dsw-alias-brand-primary)}',
      '@keyframes dshs-pulse{0%,100%{opacity:1}50%{opacity:.3}}',
      '.dshs-note{margin:0;font-size:12px;line-height:1.6;color:var(--dsw-alias-label-secondary)}',
      '.dshs-toggle{width:16px;height:16px;cursor:pointer;accent-color:var(--dsw-alias-brand-primary);margin:0}',
      '.dshs-toggle:disabled{opacity:.45;cursor:not-allowed}',
      '.dshs-notice{margin:0;font-size:12px;line-height:1.6}',
      '.dshs-notice--ok{color:var(--dsw-alias-state-success-primary)}',
      '.dshs-notice--error{color:var(--dsw-alias-state-error-primary)}',
      '.dshs-notice--warn{color:var(--dsw-alias-state-warn-primary)}',
      '.dshs-foot{margin:0;font-size:12px;color:var(--dsw-alias-label-secondary);opacity:.8}',
      '@media (prefers-reduced-motion:reduce){.dshs-rec-dot{animation:none}.dshs-btn{transition:none}}',
      '.dshc-wrap{position:relative;display:inline-flex;align-items:center}',
      '.dshc-split{display:inline-flex;align-items:center;height:28px;border-radius:var(--dsw-radius-sm);background-color:transparent;color:var(--dsw-alias-label-secondary);transition:background-color .1s ease}',
      '.dshc-main,.dshc-caret{display:inline-flex;align-items:center;justify-content:center;height:28px;border:none;background-color:transparent;color:inherit;font:inherit;font-size:13px;font-weight:500;line-height:20px;cursor:pointer;white-space:nowrap;user-select:none;padding:0}',
      '.dshc-main{gap:6px;padding:0 6px 0 8px;border-radius:var(--dsw-radius-sm) 0 0 var(--dsw-radius-sm)}',
      '.dshc-caret{width:18px;border-radius:0 var(--dsw-radius-sm) var(--dsw-radius-sm) 0;border-left:1px solid var(--dsw-alias-border-l1)}',
      '@media (hover:hover){.dshc-split:hover{background-color:var(--dsw-alias-interactive-bg-hover)}}',
      '.dshc-main:focus-visible,.dshc-caret:focus-visible{outline:2px solid color-mix(in srgb,var(--dsw-alias-brand-primary) 45%,transparent);outline-offset:1px}',
      '.dshc-main:disabled{cursor:progress;opacity:.65}',
      '.dshc-menu{z-index:9999;min-width:232px;padding:6px;border-radius:10px;border:1px solid var(--dsw-alias-border-l1);background:var(--dsw-alias-bg-layer-1,var(--dsw-alias-bg-base));box-shadow:0 8px 24px rgba(0,0,0,.18);color:var(--dsw-alias-label-primary);box-sizing:border-box}',
      '.dshc-menuItem{display:flex;align-items:flex-start;gap:8px;width:100%;padding:8px;border:none;border-radius:6px;background:transparent;color:inherit;font:inherit;text-align:left;cursor:pointer}',
      '.dshc-menuItem:hover{background:var(--dsw-alias-interactive-bg-hover)}',
      '.dshc-check{width:16px;flex:none;color:var(--dsw-alias-brand-primary);font-size:13px;line-height:18px}',
      '.dshc-menuText{display:flex;flex-direction:column;gap:2px}',
      '.dshc-menuTitle{font-size:13px;font-weight:500}',
      '.dshc-menuHint{font-size:11px;color:var(--dsw-alias-label-secondary);line-height:1.4}',
      '.dshc-notice{position:absolute;bottom:calc(100% + 8px);left:0;z-index:9999;padding:6px 10px;border-radius:8px;background:var(--dsw-alias-bg-layer-1);border:1px solid var(--dsw-alias-state-error-primary);color:var(--dsw-alias-state-error-primary);font-size:12px;white-space:nowrap}',
      '@media (max-width:860px){.dshc-label{display:none}.dshc-main{padding:0 6px}}',
    ].join('')

    function installStyles() {
      if (typeof document === 'undefined') return
      if (document.getElementById('dshs-settings-style')) return
      var el = document.createElement('style')
      el.id = 'dshs-settings-style'
      el.textContent = CSS
      document.head.appendChild(el)
    }

    /** Composer split control: screenshot button + caret menu with auto-paste toggle. */
    function ComposerEntry(props) {
      var ctx = props.__ctx
      var t = copyFor(ctx)
      var menuOpenState = React.useState(false)
      var menuOpen = menuOpenState[0], setMenuOpen = menuOpenState[1]
      var busyState = React.useState(false)
      var busy = busyState[0], setBusy = busyState[1]
      var enabledState = React.useState(false)
      var enabled = enabledState[0], setEnabled = enabledState[1]
      var formState = React.useState(null)
      var form = formState[0], setForm = formState[1]
      var noticeState = React.useState('')
      var notice = noticeState[0], setNotice = noticeState[1]
      var menuPosState = React.useState(null)
      var menuPos = menuPosState[0], setMenuPos = menuPosState[1]
      var caretRef = React.useRef(null)
      var mounted = React.useRef(true)

      React.useEffect(function () {
        mounted.current = true
        return function () { mounted.current = false }
      }, [])

      React.useEffect(function () {
        var disposed = false
        var offBinding, offForm
        function attach(f) {
          if (offForm) { try { offForm() } catch (e) {} offForm = undefined }
          if (!f || disposed) return
          var apply = function () {
            if (disposed) return
            var snap = f.getSnapshot()
            var val = snap && snap.status === 'ready' ? snap.value : undefined
            if (val && val.autoPasteToDsh !== undefined) {
              var v = unwrap(val.autoPasteToDsh)
              if (typeof v === 'boolean') setEnabled(v)
            }
          }
          offForm = f.subscribe(apply)
          apply()
        }
        function bind() {
          var forms = ctx.get && ctx.get('configForms')
          if (!forms || typeof forms.whileServed !== 'function') return false
          offBinding = forms.whileServed(NS_CANDIDATES, function (served) {
            var ns = NS_CANDIDATES.find(function (c) { return served.has(c) }) ||
              Array.from(served).find(function (c) { return /screenshot/i.test(c) })
            if (ns === undefined) return undefined
            var f = forms.get(ns)
            setForm(f)
            attach(f)
            return function () { attach(null); if (!disposed) setForm(null) }
          })
          return true
        }
        var retries = 0, timer
        if (!bind()) {
          timer = setInterval(function () {
            retries += 1
            if (disposed || retries > 40) { clearInterval(timer); return }
            if (bind()) clearInterval(timer)
          }, 250)
        }
        return function () {
          disposed = true
          if (timer) clearInterval(timer)
          if (offBinding) { try { offBinding() } catch (e) {} }
          if (offForm) { try { offForm() } catch (e) {} }
        }
      }, [ctx])

      // Fallback when configForms is unavailable: read the daemon's live status.
      React.useEffect(function () {
        var active = true
        if (form) return function () { active = false }
        function poll() {
          api(fetch, STATUS_PATH, { method: 'GET' }).then(function (r) {
            if (!active || !r.body || typeof r.body.autoPasteToDsh !== 'boolean') return
            setEnabled(!!r.body.autoPasteToDsh)
          }).catch(function () {})
        }
        poll()
        var timer = setInterval(poll, 5000)
        return function () { active = false; clearInterval(timer) }
      }, [form])

      React.useEffect(function () {
        if (!menuOpen) return undefined
        function onDocDown(e) {
          if (caretRef.current && caretRef.current.contains(e.target)) return
          if (e.target && e.target.closest && e.target.closest('.dshc-menu')) return
          setMenuOpen(false)
        }
        function onKey(e) { if (e.key === 'Escape') setMenuOpen(false) }
        document.addEventListener('mousedown', onDocDown, true)
        document.addEventListener('keydown', onKey, true)
        return function () {
          document.removeEventListener('mousedown', onDocDown, true)
          document.removeEventListener('keydown', onKey, true)
        }
      }, [menuOpen])

      function onCapture() {
        setMenuOpen(false)
        if (busy) return
        setBusy(true)
        setNotice('')
        api(fetch, CAPTURE_PATH, { method: 'POST' }).then(function (r) {
          if (!mounted.current) return
          setBusy(false)
          if (!r.ok || (r.body && r.body.ok === false && !r.body.cancelled)) setNotice(t.composerFailed)
          else setTimeout(function () { if (mounted.current) setNotice('') }, 2500)
        }).catch(function () {
          if (!mounted.current) return
          setBusy(false)
          setNotice(t.composerFailed)
        })
      }

      function onToggle() {
        var next = !enabled
        setEnabled(next)
        setNotice('')
        if (!form) {
          setEnabled(!next)
          setNotice(t.composerSaveFailed)
          return
        }
        Promise.resolve(form.set('autoPasteToDsh', next)).then(function (ok) {
          if (!mounted.current) return
          if (!ok) {
            setEnabled(!next)
            setNotice(t.composerSaveFailed)
          }
        }).catch(function () {
          if (!mounted.current) return
          setEnabled(!next)
          setNotice(t.composerSaveFailed)
        })
      }

      function onMenu() {
        if (menuOpen) { setMenuOpen(false); return }
        var rect = caretRef.current && caretRef.current.getBoundingClientRect()
        if (rect) setMenuPos({ bottom: Math.max(8, window.innerHeight - rect.top + 6), right: Math.max(8, window.innerWidth - rect.right) })
        else setMenuPos(null)
        setMenuOpen(true)
      }

      var menu = menuOpen
        ? h('div', {
          className: 'dshc-menu', role: 'menu', 'aria-label': t.composerMenu,
          style: menuPos ? { position: 'fixed', bottom: menuPos.bottom, right: menuPos.right } : undefined,
        }, h('button', {
          type: 'button', className: 'dshc-menuItem', role: 'menuitemcheckbox',
          'aria-checked': enabled, onClick: onToggle,
        },
          h('span', { className: 'dshc-check' }, enabled ? '✓' : ''),
          h('span', { className: 'dshc-menuText' },
            h('span', { className: 'dshc-menuTitle' }, t.composerAutoPaste),
            h('span', { className: 'dshc-menuHint' }, t.composerAutoPasteHint))))
        : null
      if (menu && createPortal && typeof document !== 'undefined') menu = createPortal(menu, document.body)

      return h('span', { className: 'dshc-wrap' },
        h('span', { className: 'dshc-split' },
          h('button', {
            type: 'button', className: 'dshc-main', title: t.composerTip,
            'aria-label': t.composerLabel, disabled: busy, onClick: onCapture,
          },
            h('svg', { viewBox: '0 0 16 16', width: 14, height: 14, 'aria-hidden': 'true' },
              h('path', {
                d: 'M2 5.5 V3.5 A1 1 0 0 1 3 2.5 H5 M11 2.5 H13 A1 1 0 0 1 14 3.5 V5.5 M14 10.5 V12.5 A1 1 0 0 1 13 13.5 H11 M5 13.5 H3 A1 1 0 0 1 2 12.5 V10.5 M5.5 5.5 H10.5 V10.5 H5.5 Z',
                fill: 'none', stroke: 'currentColor', 'stroke-width': 1.35,
                'stroke-linecap': 'round', 'stroke-linejoin': 'round',
              })),
            h('span', { className: 'dshc-label' }, busy ? t.composerBusy : t.composerLabel)),
          h('button', {
            ref: caretRef, type: 'button', className: 'dshc-caret', title: t.composerMenu,
            'aria-label': t.composerMenu, 'aria-haspopup': 'menu',
            'aria-expanded': menuOpen, onClick: onMenu,
          }, h('svg', { viewBox: '0 0 12 12', width: 10, height: 10, 'aria-hidden': 'true' },
            h('path', {
              d: 'M2.5 4.5 L6 8 L9.5 4.5', fill: 'none', stroke: 'currentColor',
              'stroke-width': 1.5, 'stroke-linecap': 'round', 'stroke-linejoin': 'round',
            })))),
        menu,
        notice ? h('span', { className: 'dshc-notice', role: 'alert' }, notice) : null)
    }

    function registerSettings(ctx) {
      try {
        return ctx.slots.inject(SETTINGS_SLOT, function () {
          return ctx.slots.register({
            name: SETTINGS_SLOT,
            id: SETTINGS_ENTRY_ID,
            order: SETTINGS_ORDER,
            label: function () { return copyFor(ctx).nav },
          }, function SettingsSection() {
            return h(SettingsPage, { ctx: ctx })
          })
        })
      } catch (error) {
        try { console.error('[dsh-hotkey-screenshot] settings section registration failed:', error) } catch (e) {}
        return undefined
      }
    }

    function registerIcon(ctx) {
      try {
        return ctx.slots.inject(SETTINGS_ICON_SLOT, function () {
          return ctx.slots.register({
            name: SETTINGS_ICON_SLOT,
            id: SETTINGS_ENTRY_ID,
            order: SETTINGS_ORDER,
            label: function () { return copyFor(ctx).nav },
          }, SettingsNavIcon)
        })
      } catch (error) {
        try { console.error('[dsh-hotkey-screenshot] settings icon registration failed:', error) } catch (e) {}
        return undefined
      }
    }

    function registerComposerButton(ctx) {
      try {
        return ctx.slots.inject(COMPOSER_SLOT, function () {
          return ctx.slots.register({
            name: COMPOSER_SLOT,
            id: COMPOSER_ENTRY_ID,
            order: COMPOSER_ORDER,
            label: function () { return copyFor(ctx).composerLabel },
          }, function ComposerSlot() {
            return h(ComposerEntry, { __ctx: ctx })
          })
        })
      } catch (error) {
        try { console.error('[dsh-hotkey-screenshot] composer button registration failed:', error) } catch (e) {}
        return undefined
      }
    }

    var inject = ['slots', 'locale']

    function apply(ctx) {
      installStyles()
      registerSettings(ctx)
      registerIcon(ctx)
      registerComposerButton(ctx)
    }

    exports.apply = apply
    exports.inject = inject
    exports.__internals = { comboFromEvent: comboFromEvent, unwrap: unwrap, STRINGS: STRINGS }
    return module.exports
  },
})
