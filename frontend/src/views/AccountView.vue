<script setup lang="ts">
/**
 * Account self-service page.
 *
 * Shows the logged-in user's profile (display name, role, balance, last
 * login) and a "change password" form that requires the old password.
 *
 * The page is shared by the admin and user layouts so both kinds of
 * accounts have one canonical place to manage themselves.
 */
import { useStorage } from '@vueuse/core'
import { LoaderCircle, ShieldCheck } from 'lucide-vue-next'
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  changeMyPassword,
  getMe,
  type UserProfile,
} from '@/lib/user-api'

const { t, locale } = useI18n()
const route = useRoute()

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const userToken = useStorage('soloapi.user.token', '')
const currentToken = computed(() => route.path.startsWith('/user') ? userToken.value : adminToken.value)

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: currentToken.value.trim(),
}))

const profile = ref<UserProfile | null>(null)
const loading = ref(false)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)
const submitting = ref(false)

const passwordForm = reactive({
  oldPassword: '',
  newPassword: '',
  confirmPassword: '',
})

async function loadProfile() {
  loading.value = true
  feedback.value = null
  try {
    profile.value = await getMe(connection.value)
  } catch (e) {
    feedback.value = { type: 'error', message: e instanceof Error ? e.message : t('account.loadFailed') }
  } finally {
    loading.value = false
  }
}

onMounted(loadProfile)

async function handleChangePassword() {
  feedback.value = null
  if (!passwordForm.oldPassword || !passwordForm.newPassword) {
    feedback.value = { type: 'error', message: t('account.passwordRequired') }
    return
  }
  if (passwordForm.newPassword.length < 4) {
    feedback.value = { type: 'error', message: t('account.passwordTooShort') }
    return
  }
  if (passwordForm.newPassword !== passwordForm.confirmPassword) {
    feedback.value = { type: 'error', message: t('account.passwordMismatch') }
    return
  }
  submitting.value = true
  try {
    await changeMyPassword(connection.value, passwordForm.oldPassword, passwordForm.newPassword)
    feedback.value = { type: 'success', message: t('account.passwordChanged') }
    passwordForm.oldPassword = ''
    passwordForm.newPassword = ''
    passwordForm.confirmPassword = ''
  } catch (e) {
    feedback.value = { type: 'error', message: e instanceof Error ? e.message : t('account.passwordChangeFailed') }
  } finally {
    submitting.value = false
  }
}

function formatTime(ts: number | null): string {
  if (!ts) return '—'
  return new Date(ts * 1000).toLocaleString(locale.value)
}
</script>

<template>
  <div class="space-y-6">
    <div>
      <h1 class="text-2xl font-bold tracking-tight">{{ t('account.title') }}</h1>
      <p class="text-sm text-muted-foreground">{{ t('account.description') }}</p>
    </div>

    <div
      v-if="feedback"
      :class="[
        'rounded-md border px-4 py-2 text-sm',
        feedback.type === 'success'
          ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
          : 'border-rose-200 bg-rose-50 text-rose-700',
      ]"
    >
      {{ feedback.message }}
    </div>

    <Card>
      <CardHeader>
        <CardTitle class="flex items-center gap-2">
          <ShieldCheck class="size-5 text-violet-600" />
          {{ t('account.profileTitle') }}
        </CardTitle>
        <CardDescription>{{ t('account.profileDescription') }}</CardDescription>
      </CardHeader>
      <CardContent>
        <div v-if="loading" class="flex items-center gap-2 text-sm text-muted-foreground">
          <LoaderCircle class="size-4 animate-spin" />
          {{ t('common.loading') }}
        </div>
        <div v-else-if="profile" class="grid gap-3 text-sm md:grid-cols-2">
          <div>
            <div class="text-xs text-muted-foreground">{{ t('users.username') }}</div>
            <div class="font-medium">{{ profile.username }}</div>
          </div>
          <div>
            <div class="text-xs text-muted-foreground">{{ t('users.displayName') }}</div>
            <div class="font-medium">{{ profile.display_name }}</div>
          </div>
          <div>
            <div class="text-xs text-muted-foreground">{{ t('common.role') }}</div>
            <div class="font-medium capitalize">{{ profile.role }}</div>
          </div>
          <div>
            <div class="text-xs text-muted-foreground">{{ t('common.status') }}</div>
            <div class="font-medium capitalize">{{ profile.status }}</div>
          </div>
          <div>
            <div class="text-xs text-muted-foreground">{{ t('common.email') }}</div>
            <div class="font-medium">{{ profile.email || '—' }}</div>
          </div>
          <div>
            <div class="text-xs text-muted-foreground">{{ t('common.balance') }}</div>
            <div class="font-medium font-mono">{{ Number(profile.balance || 0).toFixed(2) }}</div>
          </div>
          <div>
            <div class="text-xs text-muted-foreground">{{ t('account.lastLogin') }}</div>
            <div class="font-medium">{{ formatTime(profile.last_login_at) }}</div>
          </div>
          <div>
            <div class="text-xs text-muted-foreground">{{ t('common.createdAt') }}</div>
            <div class="font-medium">{{ formatTime(profile.created_at) }}</div>
          </div>
        </div>
      </CardContent>
    </Card>

    <Card>
      <CardHeader>
        <CardTitle>{{ t('account.changePasswordTitle') }}</CardTitle>
        <CardDescription>{{ t('account.changePasswordDescription') }}</CardDescription>
      </CardHeader>
      <CardContent>
        <div class="grid max-w-md gap-4">
          <div class="space-y-2">
            <Label for="old-pwd">{{ t('account.oldPassword') }}</Label>
            <Input
              id="old-pwd"
              v-model="passwordForm.oldPassword"
              type="password"
              autocomplete="current-password"
            />
          </div>
          <div class="space-y-2">
            <Label for="new-pwd">{{ t('account.newPassword') }}</Label>
            <Input
              id="new-pwd"
              v-model="passwordForm.newPassword"
              type="password"
              autocomplete="new-password"
            />
          </div>
          <div class="space-y-2">
            <Label for="confirm-pwd">{{ t('account.confirmPassword') }}</Label>
            <Input
              id="confirm-pwd"
              v-model="passwordForm.confirmPassword"
              type="password"
              autocomplete="new-password"
              @keydown.enter="handleChangePassword"
            />
          </div>
          <Button :disabled="submitting" @click="handleChangePassword">
            <LoaderCircle v-if="submitting" class="mr-2 size-4 animate-spin" />
            {{ t('account.submitChange') }}
          </Button>
        </div>
      </CardContent>
    </Card>
  </div>
</template>
