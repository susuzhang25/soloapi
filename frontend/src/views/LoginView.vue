<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { ChevronDown, ChevronUp, Eye, EyeOff, LoaderCircle, Zap } from 'lucide-vue-next'
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import LanguageSwitcher from '@/components/LanguageSwitcher.vue'

const router = useRouter()
const { t } = useI18n()

const baseUrl = useStorage('soloapi.admin.base-url', '')

const username = ref('')
const password = ref('')

const isSubmitting = ref(false)
const error = ref('')
const showPassword = ref(false)
const showServerConfig = ref(!!baseUrl.value)

// "register" mode is auto-detected when the gateway has zero admins yet —
// the first visitor of a fresh install gets to create the root account.
const mode = ref<'login' | 'register'>('login')
const initialised = ref(false)

function apiBase(): string {
  return baseUrl.value.trim().replace(/\/+$/, '') || window.location.origin
}

async function detectSetupState() {
  try {
    const r = await fetch(`${apiBase()}/auth/setup-status`)
    if (r.ok) {
      const data = await r.json()
      mode.value = data.needs_setup ? 'register' : 'login'
    }
  } catch {
    // Network problems just leave us on the login form.
  } finally {
    initialised.value = true
  }
}

onMounted(detectSetupState)

async function handleSubmit() {
  error.value = ''
  isSubmitting.value = true

  try {
    if (mode.value === 'register') {
      // Create the first admin, then immediately log in with the same creds.
      const reg = await fetch(`${apiBase()}/auth/register-admin`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: username.value, password: password.value }),
      })
      if (!reg.ok) {
        const data = await reg.json().catch(() => ({}))
        throw new Error(data.detail || t('login.registerFailed'))
      }
      mode.value = 'login'
    }

    const response = await fetch(`${apiBase()}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: username.value, password: password.value }),
    })

    if (!response.ok) {
      const data = await response.json()
      throw new Error(data.detail || t('login.failed'))
    }

    const data = await response.json()
    localStorage.setItem('soloapi.admin.token', data.token)
    if (data.role === 'admin') {
      router.replace('/admin/providers')
    } else {
      router.replace('/user/keys')
    }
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
          <span class="text-2xl font-bold tracking-tight text-slate-900">SoloAPI</span>
        </div>

        <h1 class="text-4xl leading-tight font-bold text-slate-800">
          Product Backend<br>
          <span class="bg-gradient-to-r from-violet-600 to-cyan-500 bg-clip-text text-transparent">for AI Apps</span>
        </h1>

        <p class="text-lg leading-relaxed text-slate-500">
          SoloAPI is more than an API gateway — it's an open-source product backend for AI apps. Users, credits, model gateway, usage billing, task tracking and artifact management.
        </p>

        <div class="flex flex-wrap gap-x-6 gap-y-3 pt-4">
          <div class="space-y-1">
            <div class="text-sm font-semibold text-slate-700">模型网关</div>
            <div class="text-xs text-slate-400">Multi-provider routing</div>
          </div>
          <div class="space-y-1">
            <div class="text-sm font-semibold text-slate-700">用量计费</div>
            <div class="text-xs text-slate-400">Usage &amp; billing</div>
          </div>
          <div class="space-y-1">
            <div class="text-sm font-semibold text-slate-700">用户管理</div>
            <div class="text-xs text-slate-400">Credits &amp; keys</div>
          </div>
          <div class="space-y-1">
            <div class="text-sm font-semibold text-slate-700">开源</div>
            <div class="text-xs text-slate-400">AGPL + Commercial</div>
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
          <span class="text-xl font-bold text-slate-900">SoloAPI</span>
        </div>

        <div class="space-y-2">
          <h2 class="text-2xl font-semibold text-slate-900">
            {{ mode === 'register' ? t('login.firstAdminTitle') : t('login.title') }}
          </h2>
          <p class="text-sm text-slate-500">
            {{ mode === 'register' ? t('login.firstAdminDescription') : t('login.description') }}
          </p>
        </div>

        <div class="space-y-5">
          <div class="space-y-1.5">
            <label for="username" class="block text-xs font-medium text-slate-600">{{ t('login.username') }}</label>
            <Input
              id="username"
              v-model="username"
              class="h-11 rounded-lg border-slate-200 bg-white text-sm text-slate-900 transition-colors placeholder:text-slate-400 focus:border-violet-500 focus:ring-violet-500/20"
              :placeholder="t('login.usernamePlaceholder')"
              autocomplete="username"
            />
          </div>

          <div class="space-y-1.5">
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

          <div
            v-if="error"
            class="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700"
          >
            {{ error }}
          </div>

          <Button
            class="h-11 w-full rounded-lg bg-gradient-to-r from-violet-600 to-cyan-500 text-sm font-medium text-white shadow-lg shadow-violet-600/25 transition-all hover:shadow-violet-500/30 hover:brightness-110 disabled:opacity-50"
            :disabled="!initialised || isSubmitting || !username.trim() || !password.trim()"
            @click="handleSubmit"
          >
            <LoaderCircle v-if="isSubmitting" class="mr-2 size-4 animate-spin" />
            {{
              isSubmitting
                ? t('login.signingIn')
                : mode === 'register'
                  ? t('login.createAdmin')
                  : t('login.signIn')
            }}
          </Button>

          <!-- Server URL — collapsed by default, expand to configure -->
          <div class="space-y-2">
            <button
              type="button"
              class="flex w-full items-center justify-center gap-1.5 text-xs font-medium text-slate-400 transition-colors hover:text-slate-600"
              @click="showServerConfig = !showServerConfig"
            >
              <component :is="showServerConfig ? ChevronUp : ChevronDown" class="size-3.5" />
              {{ t('login.serverUrl') }}
            </button>
            <div v-if="showServerConfig" class="space-y-1.5">
              <Input
                v-model="baseUrl"
                class="h-10 rounded-lg border-slate-200 bg-white text-sm text-slate-900 transition-colors placeholder:text-slate-400 focus:border-violet-500 focus:ring-violet-500/20"
                :placeholder="t('settings.backendUrlPlaceholder')"
                @change="detectSetupState"
              />
              <p class="text-[11px] text-slate-400">{{ t('settings.backendUrlHelp') }}</p>
            </div>
          </div>
        </div>

        <p class="text-center text-xs text-slate-400">SoloAPI &mdash; Open Source Product Backend for AI Apps</p>
      </div>
    </div>
  </div>
</template>
