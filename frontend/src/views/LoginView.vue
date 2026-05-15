<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { Eye, EyeOff, LoaderCircle, Lock } from 'lucide-vue-next'
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import LanguageSwitcher from '@/components/LanguageSwitcher.vue'
import { Label } from '@/components/ui/label'

const router = useRouter()
const { t } = useI18n()

const baseUrl = useStorage('soloapi.admin.base-url', 'http://localhost:8000')
const baseUrlInput = ref(baseUrl.value)

const username = ref('')
const password = ref('')

const isSubmitting = ref(false)
const error = ref('')
const showPassword = ref(false)

async function handleLogin() {
  error.value = ''
  isSubmitting.value = true

  baseUrl.value = baseUrlInput.value.trim() || 'http://localhost:8000'

  try {
    const response = await fetch(`${baseUrl.value}/auth/login`, {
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
  <div class="flex min-h-screen items-center justify-center bg-gradient-to-br from-slate-950 via-slate-900 to-cyan-950">
    <Card class="w-full max-w-md border-white/10 bg-white/[0.04] text-white shadow-2xl shadow-cyan-950/30 backdrop-blur-xl">
      <CardHeader class="space-y-4 pb-6">
        <div class="mx-auto flex size-14 items-center justify-center rounded-2xl bg-sidebar-primary text-sidebar-primary-foreground shadow-lg shadow-cyan-950/30">
          <Lock class="size-6" />
        </div>
        <div class="text-center">
          <CardTitle class="text-xl font-semibold tracking-tight">
            {{ t('login.title') }}
          </CardTitle>
          <CardDescription class="mt-1 text-slate-400 text-sm">
            {{ t('login.description') }}
          </CardDescription>
        </div>
      </CardHeader>

      <CardContent class="space-y-5">
        <div class="flex justify-end">
          <LanguageSwitcher />
        </div>

        <div class="space-y-2">
          <Label for="base-url" class="text-sm text-slate-300">{{ t('login.serverUrl') }}</Label>
          <Input
            id="base-url"
            v-model="baseUrlInput"
            class="border-white/10 bg-white/[0.04] text-white placeholder:text-slate-500"
            placeholder="http://localhost:8000"
          />
        </div>

        <div class="space-y-2">
          <Label for="username" class="text-sm text-slate-300">{{ t('login.username') }}</Label>
          <Input
            id="username"
            v-model="username"
            class="border-white/10 bg-white/[0.04] text-white placeholder:text-slate-500"
            :placeholder="t('login.usernamePlaceholder')"
            autocomplete="username"
          />
        </div>

        <div class="space-y-2">
          <Label for="password" class="text-sm text-slate-300">{{ t('login.password') }}</Label>
          <div class="relative">
            <Input
              id="password"
              v-model="password"
              :type="showPassword ? 'text' : 'password'"
              class="border-white/10 bg-white/[0.04] pr-10 text-white placeholder:text-slate-500"
              :placeholder="t('login.passwordPlaceholder')"
              autocomplete="current-password"
              @keydown.enter="handleLogin"
            />
            <button
              type="button"
              class="absolute inset-y-0 right-3 flex items-center text-slate-400 transition hover:text-white"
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
          class="flex items-center gap-2 rounded-xl border border-rose-400/30 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-300"
        >
          {{ error }}
        </div>

        <Button
          class="w-full bg-sidebar-primary text-sidebar-primary-foreground hover:bg-sidebar-primary/90"
          :disabled="isSubmitting || !username.trim() || !password.trim()"
          @click="handleLogin"
        >
          <LoaderCircle v-if="isSubmitting" class="mr-2 size-4 animate-spin" />
          {{ isSubmitting ? t('login.signingIn') : t('login.signIn') }}
        </Button>
      </CardContent>
    </Card>
  </div>
</template>
