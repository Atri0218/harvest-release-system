import { computed, onBeforeUnmount, ref } from 'vue'

/**
 * 语音录入（Web Speech API 封装）。
 *
 * 只做一件事：把麦克风里说的话变成文本交给调用方，识别失败要有明确原因。
 * 这是「云识别」：Chrome 走 Google 服务、Edge 走微软服务、Safari 走苹果服务，
 * 所以断网、内网或 Chrome 在国内都可能直接报 network，必须允许退回文字输入。
 */

export interface SpeechFailure {
  code: string
  message: string
  hint: string
}

export interface SpeechInputOptions {
  lang?: string
  /** 单次最长聆听时长，防止用户忘记点击停止 */
  maxSeconds?: number
  /** 每次识别出文本（含临时结果）都会回调完整文本 */
  onText?: (text: string) => void
}

const ERROR_TEXT: Record<string, Omit<SpeechFailure, 'code'>> = {
  'not-allowed': {
    message: '麦克风权限被拒绝',
    hint: '点击地址栏左侧的图标允许使用麦克风，或直接用文字输入',
  },
  'service-not-allowed': {
    message: '浏览器禁止了语音识别服务',
    hint: '当前环境不允许联网识别，请改用文字输入',
  },
  network: {
    message: '语音服务不可达',
    hint: 'Chrome 的识别服务在境外常被阻断，建议换 Edge，或直接用文字输入',
  },
  'audio-capture': {
    message: '没有检测到麦克风',
    hint: '检查麦克风是否接好、是否被系统识别',
  },
  'no-speech': {
    message: '没有听到声音',
    hint: '靠近麦克风再说一次',
  },
  'language-not-supported': {
    message: '浏览器不支持中文识别',
    hint: '请改用文字输入',
  },
  aborted: {
    message: '识别已取消',
    hint: '可重新点击麦克风继续',
  },
}

function resolveCtor(): SpeechRecognitionCtor | null {
  if (typeof window === 'undefined') return null
  return window.SpeechRecognition ?? window.webkitSpeechRecognition ?? null
}

function resolveBlocked(): string | null {
  if (typeof window === 'undefined') return '当前环境不支持语音录入'
  const secure =
    window.isSecureContext ||
    ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname)
  if (!secure) {
    return '语音录入需要 https 或本地地址，当前是局域网 IP 访问，请改用文字输入'
  }
  return null
}

export function useSpeechInput(options: SpeechInputOptions = {}) {
  const ctor = resolveCtor()
  const supported = computed(() => ctor !== null)
  const blocked = ref<string | null>(supported.value ? resolveBlocked() : '当前浏览器不支持语音识别，请用 Chrome、Edge 或 Safari')

  const listening = ref(false)
  const error = ref<SpeechFailure | null>(null)
  const interim = ref('')

  let recognition: SpeechRecognitionLike | null = null
  let baseText = ''
  let timer: number | null = null

  const maxSeconds = options.maxSeconds ?? 60
  const lang = options.lang ?? 'zh-CN'

  function clearTimer() {
    if (timer !== null) {
      window.clearTimeout(timer)
      timer = null
    }
  }

  function teardown() {
    clearTimer()
    listening.value = false
    if (!recognition) return
    recognition.onstart = null
    recognition.onresult = null
    recognition.onerror = null
    recognition.onend = null
    recognition = null
  }

  function stop() {
    interim.value = ''
    clearTimer()
    if (!recognition) {
      listening.value = false
      return
    }
    try {
      recognition.stop()
    } catch {
      teardown()
    }
  }

  function start(base = '') {
    if (!ctor) {
      error.value = {
        code: 'unsupported',
        message: '当前浏览器不支持语音识别',
        hint: '请改用 Chrome、Edge 或 Safari，或直接打字输入',
      }
      return
    }
    if (listening.value) return
    error.value = null
    interim.value = ''
    baseText = base

    const instance = new ctor()
    instance.lang = lang
    instance.continuous = false
    instance.interimResults = true
    instance.maxAlternatives = 1

    instance.onstart = () => {
      listening.value = true
    }

    instance.onresult = (event) => {
      let finalText = ''
      let draft = ''
      for (let i = 0; i < event.results.length; i += 1) {
        const result = event.results[i]
        const transcript = result[0]?.transcript ?? ''
        if (result.isFinal) finalText += transcript
        else draft += transcript
      }
      interim.value = draft
      const spoken = `${finalText}${draft}`.trim()
      if (spoken) options.onText?.(`${baseText}${spoken}`)
    }

    instance.onerror = (event) => {
      const mapped = ERROR_TEXT[event.error] ?? {
        message: `语音识别失败（${event.error}）`,
        hint: '请改用文字输入',
      }
      error.value = { code: event.error, ...mapped }
    }

    instance.onend = () => {
      teardown()
    }

    recognition = instance
    try {
      instance.start()
      timer = window.setTimeout(() => stop(), maxSeconds * 1000)
    } catch (exc) {
      error.value = {
        code: 'start-failed',
        message: '无法启动语音识别',
        hint: String(exc).slice(0, 80),
      }
      teardown()
    }
  }

  function toggle(base = '') {
    if (listening.value) stop()
    else start(base)
  }

  function reset() {
    error.value = null
    interim.value = ''
  }

  onBeforeUnmount(() => {
    if (recognition) {
      try {
        recognition.abort()
      } catch {
        /* 忽略卸载时的异常 */
      }
    }
    teardown()
  })

  return { supported, blocked, listening, error, interim, start, stop, toggle, reset }
}
