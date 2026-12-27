import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { existsSync, readFileSync } from 'node:fs'
import net from 'node:net'
import z from '@deepseek-ai/schemastery'

const HERE = dirname(fileURLToPath(import.meta.url))
const SCRIPT = join(HERE, 'python', 'hotkey_screenshot.py')
const HOST = '127.0.0.1'
const PORT = 18765
const DEFAULT_HOTKEY = 'Ctrl+Shift+S'
const VERSION = JSON.parse(readFileSync(join(HERE, 'package.json'), 'utf8')).version

// 设置页（configForms）可编辑的字段。volatile 字段改动时 Cordis 不会重挂插件，
// 因此 apply 每次都要通过 deref 读最新值，而不是在加载时缓存。
export const Config = z.object({
  hotkey: z.string().default(DEFAULT_HOTKEY).description('全局截图快捷键，例如 Ctrl+Shift+S').volatile(),
  pythonPath: z.string().default('').description('Python 解释器路径，留空自动查找').volatile(),
  saveDir: z.string().default('').description('截图保存目录，留空保存到 图片/DSH截图').volatile(),
  autoPasteToDsh: z.boolean().default(false).description('确认截图后自动粘贴到 DSH 输入框附件位').volatile(),
})

function deref(value) {
  if (value && typeof value === 'object' && typeof value.get === 'function') {
    try { return value.get() } catch { /* 非 volatile 引用对象 */ }
  }
  return value
}

const MODIFIER_ALIASES = {
  ctrl: 'Ctrl', control: 'Ctrl', alt: 'Alt', shift: 'Shift', win: 'Win', meta: 'Win', super: 'Win', cmd: 'Win',
}
const MODIFIER_ORDER = ['Ctrl', 'Alt', 'Shift', 'Win']
const MAIN_KEYS = new Set([
  ...'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('').concat('0123456789'.split('')),
  ...Array.from({ length: 24 }, (_, i) => `F${i + 1}`),
  'Space', 'Enter', 'Tab', 'Backspace',
])

/** 规范化快捷键串（与 Python 端 parse_hotkey 的规则一致）；非法返回 undefined。 */
export function normalizeHotkey(text) {
  if (typeof text !== 'string') return undefined
  const parts = text.split('+').map(part => part.trim())
  if (parts.length < 2 || parts.some(part => !part)) return undefined
  const modifiers = new Set()
  let main
  for (const part of parts) {
    const lowered = part.toLowerCase()
    if (MODIFIER_ALIASES[lowered]) {
      modifiers.add(MODIFIER_ALIASES[lowered])
      continue
    }
    if (main !== undefined) return undefined
    let key = part
    if (part.length === 1 && /[a-z]/i.test(part)) key = part.toUpperCase()
    else if (part.length > 1 && /^[a-z]+$/i.test(part)) key = part[0].toUpperCase() + part.slice(1).toLowerCase()
    if (!MAIN_KEYS.has(key)) return undefined
    main = key
  }
  if (main === undefined || modifiers.size === 0) return undefined
  return [...MODIFIER_ORDER.filter(mod => modifiers.has(mod)), main].join('+')
}

let daemonHandle = undefined
let starting = undefined
let appliedHotkey = undefined
let suspendTimer = undefined

const HOTKEY_SUSPEND_MAX_MS = 60000

/** 录制新快捷键期间临时挂起全局热键监听；超时自动恢复，避免设置页异常关闭后热键永久失效。 */
async function setHotkeySuspended(suspended) {
  if (suspendTimer) {
    clearTimeout(suspendTimer)
    suspendTimer = undefined
  }
  const reply = await ipc({ cmd: 'suspend_hotkey', suspended: !!suspended }, 3000)
  if (!reply?.ok) throw new Error(reply?.error || '无法切换热键挂起状态')
  if (suspended) {
    suspendTimer = setTimeout(() => {
      suspendTimer = undefined
      ipc({ cmd: 'suspend_hotkey', suspended: false }, 3000).catch(() => {})
    }, HOTKEY_SUSPEND_MAX_MS)
    if (suspendTimer.unref) suspendTimer.unref()
  }
  return !!reply.suspended
}

function log(ctx, message) {
  ctx.logger?.info?.(`[screenshot] ${message}`)
}

function ipc(request, timeoutMs = 300000) {
  return new Promise((resolve, reject) => {
    const socket = net.createConnection({ host: HOST, port: PORT })
    let settled = false
    const timer = setTimeout(() => {
      if (!settled) {
        settled = true
        socket.destroy()
        reject(new Error('截图服务响应超时'))
      }
    }, timeoutMs)
    socket.on('connect', () => {
      socket.write(JSON.stringify(request) + '\n')
    })
    let buffer = ''
    socket.on('data', chunk => {
      buffer += chunk.toString('utf8')
      const index = buffer.indexOf('\n')
      if (index >= 0) {
        settled = true
        clearTimeout(timer)
        socket.destroy()
        try {
          resolve(JSON.parse(buffer.slice(0, index)))
        } catch (error) {
          reject(new Error(`截图服务返回无效数据: ${error.message}`))
        }
      }
    })
    socket.on('error', error => {
      clearTimeout(timer)
      if (!settled) reject(new Error(`无法连接截图服务: ${error.message}`))
    })
    socket.on('close', () => {
      clearTimeout(timer)
      if (!settled) reject(new Error('截图服务连接已关闭'))
    })
  })
}

async function ping() {
  try {
    return await ipc({ cmd: 'ping' }, 1500)
  } catch {
    return undefined
  }
}

async function resolvePython(ctx, configured) {
  const candidates = [configured, process.env.DSH_PYTHON, 'python', 'python3', 'py'].filter(Boolean)
  for (const candidate of candidates) {
    try {
      const resolved = await ctx.subprocess.resolveExecutable(candidate)
      if (resolved) return resolved
    } catch {
      // 尝试下一个候选
    }
  }
  throw new Error('未找到 Python 解释器，请安装 Python 3.10+（含 Pillow），或在配置中指定 pythonPath')
}

function settings(ctx, config) {
  const hotkey = normalizeHotkey(deref(config.hotkey)) ?? DEFAULT_HOTKEY
  const pythonPath = deref(config.pythonPath) || ''
  const saveDir = deref(config.saveDir) || ''
  const autoPasteToDsh = !!deref(config.autoPasteToDsh)
  return { hotkey, pythonPath, saveDir, autoPasteToDsh }
}

async function ensureDaemon(ctx, config) {
  if (await ping()) return
  if (starting) return starting
  starting = (async () => {
    const { hotkey, pythonPath, saveDir, autoPasteToDsh } = settings(ctx, config)
    const python = await resolvePython(ctx, pythonPath)
    if (!existsSync(SCRIPT)) throw new Error(`截图脚本缺失: ${SCRIPT}`)
    daemonHandle = ctx.subprocess.spawn({
      argv: [python, SCRIPT, 'daemon', '--hotkey', hotkey],
      cwd: HERE,
      env: {
        ...process.env,
        ...(saveDir ? { DSH_SHOT_SAVE_DIR: saveDir } : {}),
        ...(autoPasteToDsh ? { DSH_AUTO_PASTE_TO_DSH: '1' } : {}),
      },
      stdio: { stdin: 'ignore', stdout: { maxBytes: 4096 }, stderr: { maxBytes: 4096 } },
      graceMs: 1500,
    })
    for (let i = 0; i < 40; i++) {
      await new Promise(resolve => setTimeout(resolve, 250))
      const pong = await ping()
      if (pong) {
        appliedHotkey = pong.hotkey || hotkey
        if (pong.hotkey !== hotkey) await ipc({ cmd: 'set_hotkey', hotkey })
        if (!!pong.autoPasteToDsh !== autoPasteToDsh) {
          await ipc({ cmd: 'set_auto_paste', enabled: autoPasteToDsh })
        }
        return
      }
    }
    throw new Error('截图服务启动失败，请检查 Python/Pillow 安装')
  })().finally(() => {
    starting = undefined
  })
  return starting
}

function success(value, content) {
  return { isError: false, value, content: content ?? [{ type: 'text', text: JSON.stringify(value, null, 2) }] }
}

function failure(message) {
  return { isError: true, value: { ok: false, error: message }, content: [{ type: 'text', text: message }] }
}

/** 浏览器跨站请求会带 Origin；只接受同源页面（curl 等无 Origin 的宿主本机调用放行）。 */
function sameOrigin(req) {
  const origin = req.headers?.origin
  if (!origin) return true
  try { return new URL(origin).host === req.headers.host } catch { return false }
}

export const inject = ['tools', 'subprocess']

export function apply(ctx, config = {}) {
  const tools = ctx.tools

  // 守护进程自愈：插件加载即拉起，并挂心跳看门狗。热键监听线程在守护进程
  // 里，一旦它意外退出，"Ctrl+Shift+S 按了没反应"——看门狗每 3 秒 ping 一次，
  // 掉了就重新拉起（ensureDaemon 内部已做 ping 去重，活着时零开销）。
  // 旧版本守护进程（无 hotkey 字段）在插件升级后可能仍然活着，先让它退出再拉起。
  let migrating
  const kickDaemon = async () => {
    if (starting || migrating) return
    try {
      const pong = await ping()
      if (pong && (!pong.hotkey || pong.version !== VERSION)) {
        migrating = ipc({ cmd: 'stop' }, 2000).catch(() => {})
        await migrating
        await new Promise(resolve => setTimeout(resolve, 400))
        migrating = undefined
        daemonHandle = undefined
        await ensureDaemon(ctx, config)
        return
      }
    } catch (error) {
      log(ctx, `截图服务检查失败: ${error.message}`)
    }
    await ensureDaemon(ctx, config)
    const { hotkey, autoPasteToDsh } = settings(ctx, config)
    const live = await ping()
    if (!live) throw new Error('截图服务未响应')
    if (live.hotkey !== hotkey) {
      const reply = await ipc({ cmd: 'set_hotkey', hotkey }, 5000)
      if (!reply?.ok) throw new Error(reply?.error || '快捷键切换失败')
      appliedHotkey = reply.hotkey
    } else {
      appliedHotkey = live.hotkey
    }
    if (!!live.autoPasteToDsh !== autoPasteToDsh) {
      await ipc({ cmd: 'set_auto_paste', enabled: autoPasteToDsh }, 5000)
    }
  }
  kickDaemon().catch(error => log(ctx, `截图服务拉起失败: ${error.message}`))
  const watchdog = setInterval(() => {
    kickDaemon().catch(error => log(ctx, `守护进程拉起失败: ${error.message}`))
  }, 1500)

  const captureTool = {
    name: 'screenshot_capture',
    description: '唤起快捷键截图工具：用户可用鼠标框选/点选窗口，画矩形、椭圆、箭头、文字、马赛克，撤销/重做、另存为 PNG。默认快捷键 Ctrl+Shift+S 也可唤起。选区内双击、按 Enter 或点完成按钮确认后，截图自动写入系统剪贴板并保存 PNG，返回截图路径与尺寸；点击工具栏「贴到 DSH」按钮或启用设置后，还会自动把结果粘贴到 DSH 输入框附件位。',
    parameters: {
      type: 'object',
      properties: {
        sourcePath: { type: 'string', description: '可选：在这张本地图片上标注，而不是截取屏幕' },
      },
    },
    output: {
      schema: {
        type: 'object',
        properties: {
          ok: { type: 'boolean' },
          cancelled: { type: 'boolean' },
          path: { type: 'string' },
          width: { type: 'number' },
          height: { type: 'number' },
          copied: { type: 'boolean' },
          pastedToDsh: { type: 'boolean' },
          error: { type: 'string' },
        },
      },
      render: (args, value) => [{ type: 'text', text: JSON.stringify(value, null, 2) }],
    },
    timeoutMs: 600000,
    async execute(args) {
      try {
        await ensureDaemon(ctx, config)
        await kickDaemon()
        const result = await ipc(
          args.sourcePath ? { cmd: 'capture_path', path: args.sourcePath } : { cmd: 'capture' },
          600000,
        )
        return success(result)
      } catch (error) {
        return failure(error.message)
      }
    },
  }

  const statusTool = {
    name: 'screenshot_status',
    description: '检查截图服务运行状态（Python 守护进程、监听端口、快捷键）。',
    parameters: { type: 'object', properties: {} },
    output: {
      schema: {
        type: 'object',
        properties: { ok: { type: 'boolean' }, running: { type: 'boolean' }, version: { type: 'string' }, autoPasteToDsh: { type: 'boolean' } },
      },
      render: (args, value) => [{ type: 'text', text: JSON.stringify(value, null, 2) }],
    },
    async execute() {
      const result = await ping()
      return success({
        ok: !!result,
        running: !!result,
        version: result?.version ?? null,
        hotkey: result ? (result.hotkey ?? appliedHotkey ?? null) : null,
        configuredHotkey: settings(ctx, config).hotkey,
        autoPasteToDsh: result ? !!result.autoPasteToDsh : settings(ctx, config).autoPasteToDsh,
      })
    },
  }

  const disposers = [
    tools.register(captureTool),
    tools.register(statusTool),
  ]

  // 状态与热键挂起接口：仅供同源已登录的设置页使用。
  // 必须用 ctx.inject 等 webServer 服务就绪后再注册——apply 同步阶段
  // ctx.get('webServer') 可能为 undefined，那样路由不会存在，设置页会一直
  // 显示“截图服务未运行”。注册返回的 disposer 挂到 scoped.effect 上，
  // 插件被禁用/重载时自动移除路由，避免下次启用时 duplicate route。
  if (typeof ctx.inject === 'function') {
    ctx.inject(['webServer'], (scoped) => {
      scoped.effect(() => {
        const webServer = scoped.webServer
        const remove = []
        const register = (path, handler) => {
          remove.push(webServer.register({ kind: 'exact', path, auth: 'required', handler }))
        }
        register('/dsh-hotkey-screenshot/status', async (req, res) => {
          const send = (status, body) => {
            const payload = JSON.stringify(body)
            res.writeHead(status, {
              'content-type': 'application/json; charset=utf-8',
              'cache-control': 'no-store',
              'content-length': Buffer.byteLength(payload),
            })
            res.end(req.method === 'HEAD' ? undefined : payload)
          }
          if (!sameOrigin(req)) return send(403, { ok: false, error: 'cross-origin request rejected' })
          if (req.method !== 'GET' && req.method !== 'HEAD') return send(405, { ok: false, error: 'method not allowed' })
          const pong = await ping()
          const { hotkey, autoPasteToDsh } = settings(ctx, config)
          return send(200, {
            ok: !!pong,
            running: !!pong,
            hotkey: pong?.hotkey ?? appliedHotkey ?? null,
            configuredHotkey: hotkey,
            version: pong?.version ?? null,
            suspended: !!pong?.suspended,
            autoPasteToDsh: pong ? !!pong.autoPasteToDsh : autoPasteToDsh,
          })
        })
        register('/dsh-hotkey-screenshot/hotkey/suspend', async (req, res) => {
          const send = (status, body) => {
            const payload = JSON.stringify(body)
            res.writeHead(status, {
              'content-type': 'application/json; charset=utf-8',
              'cache-control': 'no-store',
              'content-length': Buffer.byteLength(payload),
            })
            res.end(payload)
          }
          if (!sameOrigin(req)) return send(403, { ok: false, error: 'cross-origin request rejected' })
          if (req.method !== 'POST') return send(405, { ok: false, error: 'method not allowed' })
          try {
            const chunks = []
            let size = 0
            for await (const chunk of req) {
              size += chunk.length
              if (size > 8192) return send(413, { ok: false, error: 'payload too large' })
              chunks.push(chunk)
            }
            let body = {}
            try { body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : {} } catch { return send(400, { ok: false, error: 'invalid json' }) }
            const pong = await ping()
            if (!pong) return send(503, { ok: false, error: '截图服务未运行' })
            const suspended = await setHotkeySuspended(!!body.suspended)
            return send(200, { ok: true, suspended })
          } catch (error) {
            return send(500, { ok: false, error: error.message })
          }
        })
        register('/dsh-hotkey-screenshot/capture', async (req, res) => {
          const send = (status, body) => {
            const payload = JSON.stringify(body)
            res.writeHead(status, {
              'content-type': 'application/json; charset=utf-8',
              'cache-control': 'no-store',
              'content-length': Buffer.byteLength(payload),
            })
            res.end(payload)
          }
          if (!sameOrigin(req)) return send(403, { ok: false, error: 'cross-origin request rejected' })
          if (req.method !== 'POST') return send(405, { ok: false, error: 'method not allowed' })
          try {
            await ensureDaemon(ctx, config)
            await kickDaemon()
            const result = await ipc({ cmd: 'capture' }, 600000)
            return send(200, result)
          } catch (error) {
            return send(500, { ok: false, error: error.message })
          }
        })
        return () => {
          for (const dispose of remove) {
            try { dispose() } catch { /* ignore */ }
          }
        }
      }, 'dsh-hotkey-screenshot: settings routes')
    })
  }

  ctx.effect(() => () => {
    clearInterval(watchdog)
    if (suspendTimer) {
      clearTimeout(suspendTimer)
      suspendTimer = undefined
    }
    for (const dispose of disposers) dispose()
    if (daemonHandle) {
      try { ipc({ cmd: 'stop' }, 2000).catch(() => {}) } catch { /* ignore */ }
      daemonHandle = undefined
    }
  })

  log(ctx, `已加载，截图脚本: ${SCRIPT}`)
}
