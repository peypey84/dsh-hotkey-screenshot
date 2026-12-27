import test from 'node:test'
import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { readFile } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { normalizeHotkey, Config } from '../index.js'

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')

test('快捷键规范化：修饰键顺序、大小写与别名', () => {
  assert.equal(normalizeHotkey('Ctrl+Shift+S'), 'Ctrl+Shift+S')
  assert.equal(normalizeHotkey('shift + ctrl + s'), 'Ctrl+Shift+S')
  assert.equal(normalizeHotkey('win+alt+F4'), 'Alt+Win+F4')
  assert.equal(normalizeHotkey('control+space'), 'Ctrl+Space')
  assert.equal(normalizeHotkey('ctrl+control+1'), 'Ctrl+1')
})

test('快捷键规范化：拒绝无修饰键、多主键、空段和不支持的按键', () => {
  for (const invalid of [undefined, null, 42, '', 'S', 'Ctrl', 'Ctrl+', '+S', 'Ctrl+Shift+S+A', 'Ctrl+Hyper+S', 'Ctrl+F25', 'Ctrl+Delete']) {
    assert.equal(normalizeHotkey(invalid), undefined, `应拒绝 ${String(invalid)}`)
  }
})

test('设置默认值与公开包身份一致', () => {
  const defaults = Config({})
  assert.equal(defaults.hotkey.get(), 'Ctrl+Shift+S')
  assert.equal(defaults.pythonPath.get(), '')
  assert.equal(defaults.saveDir.get(), '')
  assert.equal(defaults.autoPasteToDsh.get(), false)
})

test('自动粘贴依赖：宿主错误有兜底，旧版守护进程会自动升级', async () => {
  const source = await readFile(join(ROOT, 'index.js'), 'utf8')
  assert.match(source, /const \{ hotkey, autoPasteToDsh \} = settings\(ctx, config\)/)
  assert.match(source, /kickDaemon\(\)\.catch\(error => log/)
  assert.match(source, /kickDaemon\(\)\.catch\(error => log\(ctx, `守护进程拉起失败/)
  assert.doesNotMatch(source, /^\s*kickDaemon\(\)\s*$/m)
  assert.match(source, /pong\.version !== VERSION/)
})

test('清单、零凭据补丁和截图声明指向仓库内真实文件', async () => {
  const pkg = JSON.parse(await readFile(join(ROOT, 'package.json'), 'utf8'))
  assert.equal(pkg.name, 'dsh-hotkey-screenshot')
  assert.equal(pkg.private, undefined)
  assert.equal(pkg.license, 'MIT')
  assert.equal(pkg.publishConfig.access, 'public')
  assert.deepEqual(pkg.os, ['win32'])
  assert.equal(pkg.peerDependencies['@deepseek-ai/schemastery'], '^3.20.0')
  assert.equal(pkg.dependencies, undefined)
  assert.equal(pkg.dsh.bundle.patch, './cordis.patch.yml')
  assert.ok(pkg.files.includes('python/hotkey_screenshot.py'))
  assert.ok(pkg.files.includes('screenshots.json'))
  assert.equal(pkg.files.includes('scripts'), false)
  assert.equal(pkg.files.includes('tests'), false)
  for (const entry of pkg.files) {
    if (entry.includes('*')) continue
    assert.equal(existsSync(join(ROOT, entry)), true, `files 条目必须存在：${entry}`)
  }
  const patch = await readFile(join(ROOT, 'cordis.patch.yml'), 'utf8')
  assert.match(patch, /id: dsh-hotkey-screenshot/)
  assert.match(patch, /name: 'dsh-hotkey-screenshot'/)
  const screenshots = JSON.parse(await readFile(join(ROOT, 'screenshots.json'), 'utf8'))
  assert.ok(screenshots.length >= 1 && screenshots.length <= 8)
  for (const relative of screenshots) {
    assert.doesNotMatch(relative, /^([/\\]|https?:)|(^|[/\\])\.\.([/\\]|$)/)
    const bytes = await readFile(join(ROOT, relative))
    assert.equal(bytes.subarray(0, 8).toString('hex'), '89504e470d0a1a0a', `${relative} 必须是真实 PNG`)
  }
})

test('公开运行时只使用 dsh-hotkey-screenshot 标识，不含开发机个人路径', async () => {
  const retiredScope = ['@', 'local'].join('')
  const retiredName = Buffer.from('6473682d776563686174', 'hex').toString()
  for (const relative of ['index.js', 'client.js', 'locale/en.json', 'locale/zh.json', 'python/hotkey_screenshot.py']) {
    const text = await readFile(join(ROOT, relative), 'utf8')
    assert.equal(text.toLowerCase().includes(retiredName), false, relative)
    assert.equal(text.includes(retiredScope), false, relative)
    assert.doesNotMatch(text, /I:\/projects|I:\\\\projects/i, relative)
    assert.equal(text.includes(Buffer.from('776563686174', 'hex').toString()), false, relative)
    assert.equal(text.includes(Buffer.from('e5beaee4bfa1', 'hex').toString()), false, relative)
  }
})
