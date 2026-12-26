// SPDX-License-Identifier: GPL-3.0-or-later
import { h, fill, icon, phone, keep, home, screen, sheet, toast, show, confirm, ib, button, card, head, row, choose, picker, progress, size, empty } from './kit/kit.js'

const time = s => { s = Math.round(s); const m = Math.floor(s / 60), p = n => String(n).padStart(2, '0'); return m >= 60 ? `${Math.floor(m / 60)}:${p(m % 60)}:${p(s % 60)}` : `${m}:${p(s % 60)}` }
const SOUND = [['mp3', 'Sound only (MP3)'], ['m4a', 'Sound only (M4A)']]
let items = [], bars = {}

const link = h('input.input', { type: 'url', placeholder: 'Paste a YouTube link', autocapitalize: 'none', autocomplete: 'off', spellcheck: false, enterKeyHint: 'go', oninput: () => clear.style.display = link.value ? '' : 'none',
  onkeydown: e => { if (e.key === 'Enter') { link.blur(); look() } } })
const clear = ib('close', 'Clear', () => { link.value = ''; clear.style.display = 'none'; fill(found); link.focus() })
const found = h('div.gap'), list = h('div')
let looking = 0

async function look(text) {
  if (text) link.value = text
  clear.style.display = link.value ? '' : 'none'
  const me = ++looking
  fill(found, h('div.card.pad.gap', h('div', 'Looking at the video…'), progress(null)))
  try {
    const v = await phone.call('look', { text: link.value })
    if (me === looking && v) offer(v)
  } catch (e) {
    if (me !== looking) return
    fill(found, h('div.card.pad.bad', e.message || 'That didn’t work. Try again.'))
    if (!e.message || e.details) show(e)
  }
}

function offer(v) {
  const many = v.kind === 'playlist'
  const options = many ? [['best', 'Best quality'], ...v.limits, ...SOUND]
    : [...v.qualities.map((q, i) => [q.res, (i ? '' : 'Best: ') + q.label + (q.size ? ` · ${size(q.size)}` : '')]), ...SOUND]
  if (!many && !v.qualities.length) options.unshift(['best', 'Best quality'])
  const label = c => (options.find(o => o[0] === c) || options[0])[1].replace(/^Best: /, '').replace(/ · .*/, '')
  // the same kind of choice as last time, when this video has it
  const last = keep.get('quality', null)
  let choice = options.some(o => o[0] === last) ? last : options[0][0]
  const go = button(many ? `Download all ${v.count}` : 'Download', async () => {
    const what = { mp3: 'MP3', m4a: 'M4A' }[choice] || label(choice)
    await phone.call('get', { choice, what })
    link.value = ''; clear.style.display = 'none'; fill(found)
    list.scrollIntoView({ behavior: 'smooth' })
  }, { kind: 'wide', icon: 'download' })
  fill(found, h('div.card', !many && v.thumbnail && h('div.thumb', h('img', { src: v.thumbnail, onerror: e => e.target.parentNode.remove() }), v.duration > 0 && h('span', time(v.duration))),
    h('div.gap', { style: { padding: '16px' } }, h('div', h('div.title', v.title), h('div.dim', many ? `Playlist · ${v.count} video${v.count === 1 ? '' : 's'}` : v.channel)),
      v.held_back && h('div.warn', 'YouTube only offers this video in low quality right now. Try again later for more.'),
      picker('Quality', options, choice, c => { choice = c; keep.set('quality', c) }, { search: false }), go,
      v.playlist && button('The whole playlist instead', () => look(v.playlist), { kind: 'plain wide' }))))
}

function draw() {
  bars = {}
  if (!items.length) return fill(list, empty('smart_display', 'Any video, in full quality', 'Paste a link, or press Share in the YouTube app and pick YT Downloader.'))
  fill(list, h('div.heading', head('Downloads'), items.some(i => i.state === 'done' || i.state === 'failed') && button('Clear', () => phone.call('clear'), { kind: 'plain small' })),
    card(items.map(i => {
      const sound = i.what === 'MP3' || i.what === 'M4A'
      const note = h('div.dim', i.state === 'waiting' ? `${i.what} · waiting` : i.state === 'done' ? `${i.what} · ${size(i.size)} · in ${i.saved.where.split('/')[0]}` : i.state === 'failed' ? i.why : `${i.what} · starting`)
      const bar = i.state === 'running' && progress(null)
      if (bar) { bars[i.id] = [note, bar, i.what]; moved(i) }
      const text = h('div.mid', h('div.name.two', i.title), note, bar && h('div', { style: { paddingTop: '8px' } }, bar))
      if (i.state === 'failed') note.style.color = 'var(--bad)'
      const end = i.state === 'done' ? ib('more_vert', 'More', () => more(i)) : i.state === 'failed' ? [ib('refresh', 'Try again', () => phone.call('again', { id: i.id })), ib('close', 'Remove', () => phone.call('stop', { id: i.id }))]
        : ib('close', 'Stop', () => phone.call('stop', { id: i.id }))
      return h('div.row.item', h(i.state === 'done' ? 'button.play' : 'div.play', { onclick: () => i.state === 'done' && phone.view(i.saved) }, h('span.badge', icon(i.state === 'done' ? 'play_arrow' : i.state === 'failed' ? 'error' : sound ? 'music_note' : 'movie')), text), end)
    })))
}
function moved(p) {
  const b = bars[p.id]
  if (!b || p.percent == null) return
  b[1].set(p.percent / 100)
  b[0].textContent = p.percent >= 99 ? `${b[2]} · finishing` : [b[2], Math.round(p.percent) + '%', p.speed && (p.speed / 1e6).toFixed(1) + ' MB/s', p.left && time(p.left) + ' left'].filter(Boolean).join(' · ')
}
async function more(i) {
  const s = sheet(i.title, card(row({ icon: 'play_arrow', name: 'Play', end: null, onclick: () => { s.close(); phone.view(i.saved) } }),
    row({ icon: 'link', name: 'Copy the video’s link', end: null, onclick: () => { s.close(); phone.copy(i.url) } }),
    row({ icon: 'close', name: 'Take off this list', about: 'The file stays on your phone.', end: null, onclick: () => { s.close(); phone.call('stop', { id: i.id }) } })))
}
async function about() {
  const box = h('div.gap', progress(null))
  sheet('About', h('div.dim', 'YT Downloader keeps its YouTube part up to date by itself. Videos go to Movies, sound to Music.'), box)
  const v = await phone.call('about')
  fill(box, Object.entries(v).map(([k, x]) => h('div', h('b', k + ' '), h('span.copyable', x))))
}

phone.on('downloads', d => { items = d; draw() })
phone.on('progress', moved)
phone.on('shared', s => { if (s.text) look((s.text.match(/https?:\/\/\S+/) || [s.text])[0]) })

clear.style.display = 'none'
home(screen({ title: 'YT Downloader', big: true, actions: ib('info', 'About', about) },
  h('div.linkbox', link, clear),
  h('div.buttons', button('Paste', async () => { const t = (await phone.paste()).trim(); t ? look(t) : toast('Copy a link first.') }, { kind: 'tonal', icon: 'content_paste' }), button('Find', () => { link.blur(); look() }, { icon: 'search' })),
  found, list))
draw()
export const started = phone.call('start').then(d => { items = d; draw() })
