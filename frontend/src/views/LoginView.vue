<script setup lang="ts">
import { Eye, EyeOff, Github, LoaderCircle, Zap } from 'lucide-vue-next'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import LanguageSwitcher from '@/components/LanguageSwitcher.vue'

const LOGIN_FETCH_TIMEOUT_MS = 8000

const router = useRouter()
const { t } = useI18n()

const username = ref('')
const password = ref('')
const displayName = ref('')
const verificationCode = ref('')
const authMode = ref<'password' | 'code' | 'register'>('password')

const isSubmitting = ref(false)
const isGoogleSubmitting = ref(false)
const isGithubSubmitting = ref(false)
const isSendingCode = ref(false)
const error = ref('')
const notice = ref('')
const codeExpiresAt = ref<number | null>(null)
const codeCountdown = ref(0)
let codeCountdownTimer: number | null = null
const showPassword = ref(false)
const googleLoginEnabled = ref(false)
const googleClientId = ref('')
const googleSettingsRedirectUri = ref('')
const githubLoginEnabled = ref(false)
const githubClientId = ref('')
const githubSettingsRedirectUri = ref('')
const emailPasswordLoginEnabled = ref(true)
const emailRegistrationEnabled = ref(false)
const emailCodeLoginEnabled = ref(false)
const resendConfigured = ref(false)
const loginContext = ref<{
  kind: 'platform' | 'product'
  host: string
  name?: string
  description?: string
  slug?: string
} | null>(null)
const emailAuthTabCount = computed(() =>
  [emailPasswordLoginEnabled.value, emailCodeLoginEnabled.value, emailRegistrationEnabled.value].filter(Boolean).length,
)
const productMode = computed(() => loginContext.value?.kind === 'product')
const brandName = computed(() => productMode.value ? (loginContext.value?.name || 'SoloAPI Product') : 'SoloAPI')
const brandDescription = computed(() =>
  productMode.value
    ? t('login.productBrandDescription', { name: brandName.value })
    : t('login.brandDescription'),
)

// "register" mode is auto-detected when the gateway has zero admins yet —
// the first visitor of a fresh install gets to create the root account.
const mode = ref<'login' | 'register'>('login')
const isHandlingOauthCallback = ref(false)
const isOauthCallback = computed(() => {
  const query = router.currentRoute.value.query
  const hasGithubCallback = typeof query.code === 'string' && typeof query.state === 'string'
  const hash = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : ''
  const hashParams = new URLSearchParams(hash)
  const hasGoogleCallback = (!!hashParams.get('id_token') || !!hashParams.get('error')) && !!hashParams.get('state')
  return hasGithubCallback || hasGoogleCallback
})
const isProcessingCallback = computed(() => isHandlingOauthCallback.value || isGoogleSubmitting.value || isGithubSubmitting.value)

function apiBase(): string {
  return window.location.origin
}

async function loginFetch(input: RequestInfo | URL, init: RequestInit = {}) {
  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort(), LOGIN_FETCH_TIMEOUT_MS)
  try {
    return await fetch(input, { ...init, signal: controller.signal })
  } finally {
    window.clearTimeout(timeout)
  }
}

async function detectSetupState() {
  if (productMode.value || window.location.pathname !== '/admin/login') {
    mode.value = 'login'
    return
  }
  try {
    const r = await loginFetch(`${apiBase()}/auth/setup-status`)
    if (r.ok) {
      const data = await r.json()
      mode.value = data.needs_setup ? 'register' : 'login'
    }
  } catch {
    // Network problems just leave us on the login form.
  }
}

onMounted(() => {
  void initialiseLoginPage()
})

onUnmounted(() => {
  stopCodeCountdown()
})

async function initialiseLoginPage() {
  isHandlingOauthCallback.value = isOauthCallback.value
  try {
    await loadLoginContext()
    await Promise.allSettled([detectSetupState(), loadGoogleSettings(), loadGithubSettings(), loadEmailSettings()])
    await handleGoogleRedirectCallback()
    await handleGithubCallback()
  } finally {
    isHandlingOauthCallback.value = false
  }
}

function routeAfterAuth(role: string) {
  const redirect = router.currentRoute.value.query.redirect
  if (typeof redirect === 'string' && redirect.startsWith(role === 'admin' ? '/admin' : '/user')) {
    router.replace(redirect)
    return
  }

  if (role === 'admin') {
    router.replace('/admin/model-gateway/providers')
  } else {
    router.replace('/user/dashboard')
  }
}

function authHeaders(contentType = false): HeadersInit {
  const headers: Record<string, string> = {
    'X-SoloAPI-Entry-Host': window.location.host,
  }
  if (contentType) headers['Content-Type'] = 'application/json'
  return headers
}

function storeAuthToken(token: string, role: string) {
  if (role === 'admin') {
    localStorage.setItem('soloapi.admin.token', token)
  } else {
    localStorage.setItem('soloapi.user.token', token)
  }
}

function stopCodeCountdown() {
  if (codeCountdownTimer !== null) {
    window.clearInterval(codeCountdownTimer)
    codeCountdownTimer = null
  }
}

function updateCodeCountdown() {
  if (!codeExpiresAt.value) {
    codeCountdown.value = 0
    stopCodeCountdown()
    return
  }
  codeCountdown.value = Math.max(0, Math.ceil((codeExpiresAt.value - Date.now()) / 1000))
  if (codeCountdown.value <= 0) stopCodeCountdown()
}

function startCodeCountdown(expiresAtSeconds: number | null, expiresInSeconds: number) {
  stopCodeCountdown()
  const fallbackExpiresAt = Date.now() + Math.max(0, expiresInSeconds) * 1000
  codeExpiresAt.value = expiresAtSeconds ? expiresAtSeconds * 1000 : fallbackExpiresAt
  updateCodeCountdown()
  codeCountdownTimer = window.setInterval(updateCodeCountdown, 1000)
}

function formatCountdown(seconds: number): string {
  const mins = Math.floor(seconds / 60)
  const secs = seconds % 60
  return `${mins}:${String(secs).padStart(2, '0')}`
}

async function loadGoogleSettings() {
  try {
    const r = await loginFetch(`${apiBase()}/auth/google-settings`, { headers: authHeaders() })
    if (!r.ok) return
    const data = await r.json()
    googleLoginEnabled.value = !!data.enabled
    googleClientId.value = data.client_id || ''
    googleSettingsRedirectUri.value = data.redirect_uri || ''
  } catch {
    googleLoginEnabled.value = false
    googleSettingsRedirectUri.value = ''
  }
}

async function loadGithubSettings() {
  try {
    const r = await loginFetch(`${apiBase()}/auth/github-settings`, { headers: authHeaders() })
    if (!r.ok) return
    const data = await r.json()
    githubLoginEnabled.value = !!data.enabled
    githubClientId.value = data.client_id || ''
    githubSettingsRedirectUri.value = data.redirect_uri || ''
  } catch {
    githubLoginEnabled.value = false
    githubSettingsRedirectUri.value = ''
  }
}

async function loadEmailSettings() {
  try {
    const r = await loginFetch(`${apiBase()}/auth/email-settings`, { headers: authHeaders() })
    if (!r.ok) return
    const data = await r.json()
    emailPasswordLoginEnabled.value = !!data.email_login_enabled
    emailRegistrationEnabled.value = !!data.email_registration_enabled
    emailCodeLoginEnabled.value = !!data.email_code_login_enabled
    resendConfigured.value = !!(data.resend_configured ?? data.smtp_configured)
    if (!emailPasswordLoginEnabled.value && authMode.value === 'password') {
      authMode.value = emailCodeLoginEnabled.value ? 'code' : emailRegistrationEnabled.value ? 'register' : 'password'
    }
  } catch {
    emailPasswordLoginEnabled.value = true
    emailRegistrationEnabled.value = false
    emailCodeLoginEnabled.value = false
    resendConfigured.value = false
  }
}

async function loadLoginContext() {
  try {
    const r = await loginFetch(`${apiBase()}/auth/login-context`, { headers: authHeaders() })
    if (!r.ok) return
    loginContext.value = await r.json()
  } catch {
    loginContext.value = { kind: 'platform', host: window.location.host }
  }
}

async function handleGoogleCredential(response: { credential?: string }) {
  if (!response.credential) return
  error.value = ''
  isGoogleSubmitting.value = true
  try {
    const r = await loginFetch(`${apiBase()}/auth/google-login`, {
      method: 'POST',
      headers: authHeaders(true),
      body: JSON.stringify({ credential: response.credential }),
    })
    if (!r.ok) {
      const data = await r.json().catch(() => ({}))
      throw new Error(data.detail || t('login.googleFailed'))
    }
    const data = await r.json()
    storeAuthToken(data.token, data.role)
    routeAfterAuth(data.role)
  } catch (e) {
    error.value = e instanceof Error ? e.message : t('login.googleFailed')
  } finally {
    isGoogleSubmitting.value = false
  }
}

function googleRedirectUri(): string {
  return googleSettingsRedirectUri.value || `${window.location.origin}/auth/google-callback`
}

function googleReturnUri(): string {
  return `${window.location.origin}${window.location.pathname}`
}

function encodeOauthState(payload: Record<string, string>): string {
  const json = JSON.stringify(payload)
  return btoa(json).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

function startGoogleLogin() {
  if (!googleClientId.value || !googleSettingsRedirectUri.value) return
  const state = crypto.randomUUID()
  const nonce = crypto.randomUUID()
  sessionStorage.setItem('soloapi.google.state', state)
  sessionStorage.setItem('soloapi.google.nonce', nonce)
  const params = new URLSearchParams({
    client_id: googleClientId.value,
    redirect_uri: googleRedirectUri(),
    response_type: 'code',
    scope: 'openid email profile',
    nonce,
    state: encodeOauthState({ state, return_uri: googleReturnUri() }),
    prompt: 'select_account',
  })
  window.location.href = `https://accounts.google.com/o/oauth2/v2/auth?${params.toString()}`
}

async function handleGoogleRedirectCallback() {
  const hash = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : ''
  if (!hash) return
  const params = new URLSearchParams(hash)
  const credential = params.get('id_token') || ''
  const callbackError = params.get('error') || ''
  const state = params.get('state') || ''
  if ((!credential && !callbackError) || !state) return
  const expected = sessionStorage.getItem('soloapi.google.state')
  sessionStorage.removeItem('soloapi.google.state')
  sessionStorage.removeItem('soloapi.google.nonce')
  window.history.replaceState({}, document.title, window.location.pathname + window.location.search)
  if (!expected || expected !== state) {
    error.value = t('login.googleFailed')
    return
  }
  if (callbackError) {
    error.value = t('login.googleFailed')
    return
  }
  await handleGoogleCredential({ credential })
}

function githubRedirectUri(): string {
  return githubSettingsRedirectUri.value || `${window.location.origin}/login`
}

function oauthReturnUri(): string {
  return `${window.location.origin}${window.location.pathname}`
}

function startGithubLogin() {
  if (!githubClientId.value || !githubSettingsRedirectUri.value) return
  const state = crypto.randomUUID()
  sessionStorage.setItem('soloapi.github.state', state)
  const params = new URLSearchParams({
    client_id: githubClientId.value,
    redirect_uri: githubRedirectUri(),
    scope: 'read:user user:email',
    state: encodeOauthState({ state, return_uri: oauthReturnUri() }),
  })
  window.location.href = `https://github.com/login/oauth/authorize?${params.toString()}`
}

async function handleGithubCallback() {
  const query = router.currentRoute.value.query
  const code = typeof query.code === 'string' ? query.code : ''
  const state = typeof query.state === 'string' ? query.state : ''
  if (!code || !state) return
  const expected = sessionStorage.getItem('soloapi.github.state')
  sessionStorage.removeItem('soloapi.github.state')
  if (!expected || expected !== state) {
    error.value = t('login.githubFailed')
    return
  }
  isGithubSubmitting.value = true
  error.value = ''
  try {
    const r = await loginFetch(`${apiBase()}/auth/github-login`, {
      method: 'POST',
      headers: authHeaders(true),
      body: JSON.stringify({ code, redirect_uri: githubRedirectUri() }),
    })
    if (!r.ok) {
      const data = await r.json().catch(() => ({}))
      throw new Error(data.detail || t('login.githubFailed'))
    }
    const data = await r.json()
    storeAuthToken(data.token, data.role)
    routeAfterAuth(data.role)
  } catch (e) {
    error.value = e instanceof Error ? e.message : t('login.githubFailed')
  } finally {
    isGithubSubmitting.value = false
  }
}

async function sendEmailCode(purpose: 'register' | 'login') {
  error.value = ''
  notice.value = ''
  isSendingCode.value = true
  try {
    const r = await loginFetch(`${apiBase()}/auth/email-code`, {
      method: 'POST',
      headers: authHeaders(true),
      body: JSON.stringify({ email: username.value, purpose }),
    })
    if (!r.ok) {
      const data = await r.json().catch(() => ({}))
      throw new Error(data.detail || t('login.emailCodeFailed'))
    }
    const data = await r.json().catch(() => ({}))
    const expiresIn = Number(data.expires_in || 300)
    startCodeCountdown(typeof data.expires_at === 'number' ? data.expires_at : null, expiresIn)
    notice.value = t('login.emailCodeSent', {
      email: username.value.trim(),
      minutes: Math.max(1, Math.ceil(expiresIn / 60)),
    })
  } catch (e) {
    error.value = e instanceof Error ? e.message : t('login.emailCodeFailed')
  } finally {
    isSendingCode.value = false
  }
}

async function handleSubmit() {
  error.value = ''
  isSubmitting.value = true

  try {
    if (mode.value === 'register') {
      // Create the first admin, then immediately log in with the same creds.
      const reg = await loginFetch(`${apiBase()}/auth/register-admin`, {
        method: 'POST',
        headers: authHeaders(true),
        body: JSON.stringify({ email: username.value, password: password.value }),
      })
      if (!reg.ok) {
        const data = await reg.json().catch(() => ({}))
        throw new Error(data.detail || t('login.registerFailed'))
      }
      mode.value = 'login'
    }

    const endpoint = authMode.value === 'register'
      ? '/auth/email-register'
      : authMode.value === 'code'
        ? '/auth/email-login'
        : '/auth/login'
    const body = authMode.value === 'register'
      ? { email: username.value, password: password.value, code: verificationCode.value, display_name: displayName.value }
      : authMode.value === 'code'
        ? { email: username.value, code: verificationCode.value }
        : { username: username.value, password: password.value }

    const response = await loginFetch(`${apiBase()}${endpoint}`, {
      method: 'POST',
      headers: authHeaders(true),
      body: JSON.stringify(body),
    })

    if (!response.ok) {
      const data = await response.json()
      throw new Error(data.detail || t('login.failed'))
    }

    const data = await response.json()
    storeAuthToken(data.token, data.role)
    routeAfterAuth(data.role)
  } catch (e) {
    error.value = e instanceof Error ? e.message : t('login.failed')
  } finally {
    isSubmitting.value = false
  }
}
</script>

<template>
  <div class="relative flex min-h-screen overflow-hidden bg-gradient-to-br from-slate-50 to-slate-100">
    <!-- Background effects -->
    <div class="pointer-events-none absolute inset-0">
      <div class="absolute -top-1/2 -left-1/2 h-full w-full rounded-full bg-gradient-to-br from-violet-200/40 via-transparent to-transparent blur-3xl" />
      <div class="absolute -right-1/3 -bottom-1/3 h-2/3 w-2/3 rounded-full bg-gradient-to-tl from-cyan-200/30 via-transparent to-transparent blur-3xl" />
    </div>

    <!-- Left panel: brand -->
    <div class="relative hidden w-1/2 flex-col items-center justify-center px-16 lg:flex">
      <div class="mx-auto max-w-md space-y-8">
        <div class="flex items-center gap-3">
          <div class="flex size-11 items-center justify-center rounded-xl bg-gradient-to-br from-violet-500 to-cyan-400 shadow-lg shadow-violet-500/25">
            <Zap class="size-5 text-white" />
          </div>
          <span class="text-2xl font-bold tracking-tight text-slate-900">{{ brandName }}</span>
        </div>

        <h1 class="text-4xl leading-tight font-bold text-slate-800">
          {{ t('login.heroTitleLine1') }}<br>
          <span class="bg-gradient-to-r from-violet-600 to-cyan-500 bg-clip-text text-transparent">{{ t('login.heroTitleHighlight') }}</span>
        </h1>

        <p class="text-lg leading-relaxed text-slate-500">
          {{ brandDescription }}
        </p>

        <div class="flex flex-wrap gap-x-6 gap-y-3 pt-4">
          <div class="space-y-1">
            <div class="text-sm font-semibold text-slate-700">{{ t('login.featureGatewayTitle') }}</div>
            <div class="text-xs text-slate-400">{{ t('login.featureGatewayDescription') }}</div>
          </div>
          <div class="space-y-1">
            <div class="text-sm font-semibold text-slate-700">{{ t('login.featureBillingTitle') }}</div>
            <div class="text-xs text-slate-400">{{ t('login.featureBillingDescription') }}</div>
          </div>
          <div class="space-y-1">
            <div class="text-sm font-semibold text-slate-700">{{ t('login.featureUsersTitle') }}</div>
            <div class="text-xs text-slate-400">{{ t('login.featureUsersDescription') }}</div>
          </div>
          <div class="space-y-1">
            <div class="text-sm font-semibold text-slate-700">{{ t('login.featureOpenSourceTitle') }}</div>
            <div class="text-xs text-slate-400">{{ t('login.featureOpenSourceDescription') }}</div>
          </div>
        </div>
      </div>
    </div>

    <!-- Right panel: login form -->
    <div class="relative flex w-full flex-col items-center justify-center px-6 lg:w-1/2">
      <div class="absolute top-6 right-6">
        <LanguageSwitcher />
      </div>

      <div class="w-full max-w-sm space-y-8">
        <!-- Mobile brand -->
        <div class="flex items-center gap-3 lg:hidden">
          <div class="flex size-10 items-center justify-center rounded-xl bg-gradient-to-br from-violet-500 to-cyan-400">
            <Zap class="size-5 text-white" />
          </div>
          <span class="text-xl font-bold text-slate-900">{{ brandName }}</span>
        </div>

        <div class="space-y-2">
          <h2 class="text-2xl font-semibold text-slate-900">
            {{ mode === 'register' ? t('login.firstAdminTitle') : productMode ? t('login.productTitle', { name: brandName }) : t('login.title') }}
          </h2>
          <p class="text-sm text-slate-500">
            {{ mode === 'register' ? t('login.firstAdminDescription') : productMode ? t('login.productDescription') : t('login.description') }}
          </p>
        </div>

        <div v-if="isProcessingCallback" class="flex h-64 items-center justify-center rounded-xl border border-slate-200 bg-white/70 text-sm text-slate-500">
          <LoaderCircle class="mr-2 size-4 animate-spin" />
          {{ t('login.signingIn') }}
        </div>

        <div v-else class="space-y-5">
          <div
            v-if="mode === 'login' && emailAuthTabCount > 1"
            class="grid gap-1 rounded-lg bg-slate-100 p-1 text-xs font-medium"
            :class="emailAuthTabCount === 2 ? 'grid-cols-2' : 'grid-cols-3'"
          >
            <button
              v-if="emailPasswordLoginEnabled"
              type="button"
              class="rounded-md px-2 py-2 transition-colors"
              :class="authMode === 'password' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700'"
              @click="authMode = 'password'"
            >
              {{ t('login.passwordLogin') }}
            </button>
            <button
              v-if="emailCodeLoginEnabled"
              type="button"
              class="rounded-md px-2 py-2 transition-colors"
              :class="authMode === 'code' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700'"
              @click="authMode = 'code'"
            >
              {{ t('login.codeLogin') }}
            </button>
            <button
              v-if="emailRegistrationEnabled"
              type="button"
              class="rounded-md px-2 py-2 transition-colors"
              :class="authMode === 'register' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700'"
              @click="authMode = 'register'"
            >
              {{ t('login.register') }}
            </button>
          </div>

          <div class="space-y-1.5">
            <label for="username" class="block text-xs font-medium text-slate-600">{{ t('login.username') }}</label>
            <Input
              id="username"
              v-model="username"
              class="h-11 rounded-lg border-slate-200 bg-white text-sm text-slate-900 transition-colors placeholder:text-slate-400 focus:border-violet-500 focus:ring-violet-500/20"
              :placeholder="t('login.usernamePlaceholder')"
              type="email"
              autocomplete="email"
            />
          </div>

          <div v-if="authMode === 'register' && mode === 'login'" class="space-y-1.5">
            <label for="display-name" class="block text-xs font-medium text-slate-600">{{ t('login.displayName') }}</label>
            <Input
              id="display-name"
              v-model="displayName"
              class="h-11 rounded-lg border-slate-200 bg-white text-sm text-slate-900 transition-colors placeholder:text-slate-400 focus:border-violet-500 focus:ring-violet-500/20"
              :placeholder="t('login.displayNamePlaceholder')"
              autocomplete="name"
            />
          </div>

          <div v-if="authMode !== 'code' || mode === 'register'" class="space-y-1.5">
            <label for="password" class="block text-xs font-medium text-slate-600">{{ t('login.password') }}</label>
            <div class="relative">
              <Input
                id="password"
                v-model="password"
                :type="showPassword ? 'text' : 'password'"
                class="h-11 rounded-lg border-slate-200 bg-white pr-11 text-sm text-slate-900 transition-colors placeholder:text-slate-400 focus:border-violet-500 focus:ring-violet-500/20"
                :placeholder="t('login.passwordPlaceholder')"
                autocomplete="current-password"
                @keydown.enter="handleSubmit"
              />
              <button
                type="button"
                class="absolute inset-y-0 right-3 flex items-center text-slate-400 transition-colors hover:text-slate-600"
                tabindex="-1"
                @click="showPassword = !showPassword"
              >
                <Eye v-if="!showPassword" class="size-4" />
                <EyeOff v-else class="size-4" />
              </button>
            </div>
          </div>

          <div v-if="mode === 'login' && authMode !== 'password'" class="space-y-1.5">
            <label for="verification-code" class="block text-xs font-medium text-slate-600">{{ t('login.verificationCode') }}</label>
            <div class="flex gap-2">
              <Input
                id="verification-code"
                v-model="verificationCode"
                class="h-11 rounded-lg border-slate-200 bg-white text-sm text-slate-900 transition-colors placeholder:text-slate-400 focus:border-violet-500 focus:ring-violet-500/20"
                :placeholder="t('login.verificationCodePlaceholder')"
                inputmode="numeric"
                maxlength="6"
                @keydown.enter="handleSubmit"
              />
              <Button
                variant="outline"
                class="h-11 shrink-0 rounded-lg"
                :disabled="!resendConfigured || isSendingCode || codeCountdown > 0 || !username.trim()"
                @click="sendEmailCode(authMode === 'register' ? 'register' : 'login')"
              >
                <LoaderCircle v-if="isSendingCode" class="mr-2 size-4 animate-spin" />
                {{ codeCountdown > 0 ? t('login.resendCodeCountdown', { time: formatCountdown(codeCountdown) }) : t('login.sendCode') }}
              </Button>
            </div>
            <p v-if="codeCountdown > 0" class="text-xs text-slate-500">
              {{ t('login.emailCodeValidFor', { time: formatCountdown(codeCountdown) }) }}
            </p>
          </div>

          <div
            v-if="notice"
            class="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700"
          >
            {{ notice }}
          </div>

          <div
            v-if="error"
            class="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700"
          >
            {{ error }}
          </div>

          <Button
            class="h-11 w-full rounded-lg bg-gradient-to-r from-violet-600 to-cyan-500 text-sm font-medium text-white shadow-lg shadow-violet-600/25 transition-all hover:shadow-violet-500/30 hover:brightness-110 disabled:opacity-50"
            :disabled="isSubmitting || !username.trim() || (authMode !== 'code' && !password.trim()) || (mode === 'login' && authMode !== 'password' && !verificationCode.trim())"
            @click="handleSubmit"
          >
            <LoaderCircle v-if="isSubmitting" class="mr-2 size-4 animate-spin" />
            {{
              isSubmitting
                ? t('login.signingIn')
                : mode === 'register'
                  ? t('login.createAdmin')
                  : authMode === 'register'
                    ? t('login.register')
                    : t('login.signIn')
            }}
          </Button>

          <div v-if="(googleLoginEnabled || githubLoginEnabled) && mode === 'login'" class="space-y-3">
            <div class="flex items-center gap-3">
              <div class="h-px flex-1 bg-slate-200" />
              <span class="text-xs text-slate-400">{{ t('login.or') }}</span>
              <div class="h-px flex-1 bg-slate-200" />
            </div>
            <Button
              v-if="googleLoginEnabled"
              variant="outline"
              class="h-11 w-full rounded-lg border-slate-200 bg-white text-sm font-medium text-slate-800 hover:bg-slate-50"
              :disabled="isGoogleSubmitting"
              @click="startGoogleLogin"
            >
              <LoaderCircle v-if="isGoogleSubmitting" class="mr-2 size-4 animate-spin" />
              <span v-else class="mr-2 inline-flex size-4 items-center justify-center rounded-full border border-slate-300 text-[11px] font-semibold text-slate-700">G</span>
              {{ t('login.googleSignIn') }}
            </Button>
            <Button
              v-if="githubLoginEnabled"
              variant="outline"
              class="h-11 w-full rounded-lg border-slate-200 bg-white text-sm font-medium text-slate-800 hover:bg-slate-50"
              :disabled="isGithubSubmitting"
              @click="startGithubLogin"
            >
              <LoaderCircle v-if="isGithubSubmitting" class="mr-2 size-4 animate-spin" />
              <Github v-else class="mr-2 size-4" />
              {{ t('login.githubSignIn') }}
            </Button>
            <p v-if="productMode" class="text-center text-[11px] leading-5 text-slate-400">
              {{ t('login.socialOauthNotice', { name: brandName }) }}
            </p>
          </div>
        </div>

        <p class="text-center text-xs text-slate-400">{{ t('login.footer') }}</p>
      </div>
    </div>
  </div>
</template>
