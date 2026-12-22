'use strict'
;(() => {
  // Every control works against the bundled example. No microphone, storage or network calls.
  const $ = s => document.querySelector(s)
  const audio = $('#audio'), play = $('#play'), seek = $('#seek'), cursor = $('.cursor')
  const plot = $('.chart'), controls = $('.switch'), options = $('.options')
  const result = $('.result')
  const notes = {
    stft: ['STFT', '亮线表示此刻较强的频率分量。'],
    fft: ['FFT', '最强谱峰在 439.75 Hz，接近标准音 A4。']
  }
  function choose(mode) {
    for (const el of controls.children) {
      el.setAttribute('aria-pressed', String(el.dataset.plot === mode))
    }
    $('#stft').hidden = mode !== 'stft'
    $('#fft').hidden = mode !== 'fft'
    plot.classList.toggle('is-fft', mode === 'fft')
    const title = document.createElement('b')
    title.textContent = notes[mode][0]
    $('#hint').replaceChildren(title, ' ' + notes[mode][1])
  }
  for (const el of controls.children) {
    el.addEventListener('click', () => choose(el.dataset.plot))
  }
  let request = 0
  const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)')
  function draw() {
    const time = Math.min(Math.max(0, audio.currentTime || 0), 4)
    seek.value = time.toFixed(2)
    $('#time').textContent = time.toFixed(2)
    cursor.hidden = time === 0 || time === 4
    cursor.style.left = (time * 25) + '%'
  }
  function move() {
    cancelAnimationFrame(request)
    draw()
    if (!audio.paused && !audio.ended && !reduceMotion.matches) request = requestAnimationFrame(move)
  }
  function reflect() {
    const active = !audio.paused && !audio.ended
    play.title = active ? '暂停合成示例' : audio.ended ? '重播合成示例' : '播放合成示例'
    play.setAttribute('aria-label',play.title)
    play.classList.toggle('playing', active)
    move()
  }
  const fail = () => {
    $('#mediaError').textContent = '声音暂时无法播放，仍可切换查看两张分析图。'
    reflect()
  }
  play.addEventListener('click', async () => {
    $('#mediaError').textContent = ''
    if (!audio.paused) return audio.pause()
    if (audio.ended || audio.currentTime >= 4) audio.currentTime = 0
    try { await audio.play() } catch (error) { if (error.name !== 'AbortError') fail() }
  })
  seek.addEventListener('input', () => {
    audio.currentTime = Number(seek.value)
    draw()
  })
  audio.addEventListener('error', fail)
  audio.addEventListener('timeupdate', draw)
  for (const event of ['play','pause','ended']) audio.addEventListener(event,reflect)
  document.addEventListener('visibilitychange', () => { if (document.hidden) audio.pause() })
  audio.volume = .48
  for (const el of [play, seek, controls, options, result]) el.hidden = false
  const replies = [
    '100 Hz 太低。原信号的频谱从 −200 Hz 延伸到 200 Hz，抽样后的频谱副本会重叠。',
    '800 Hz 足以取样，但题目求的是理论边界。试着算一算原频谱的总宽度。',
    '再想想负频率。实信号的频谱还包括 −200 Hz 到 0 Hz 这部分。',
    '答对了。原频谱从 −200 Hz 到 200 Hz，理论速率为 2 × 200 = 400 Hz。实际取样还应留出余量。'
  ]
  Array.from(options.children).forEach((el,i) => {
    el.addEventListener('click', () => {
      for (const b of options.children) {
        b.className = ''
        b.setAttribute('aria-pressed', String(b === el))
      }
      el.className = i === 3 ? 'right' : 'miss'
      result.className = 'result ' + el.className
      result.textContent = replies[i]
    })
  })
})()
