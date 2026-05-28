<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  AlertTriangle,
  CheckCircle2,
  LoaderCircle,
  Save,
  Settings2,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import {
  getGatewaySettings,
  updateGatewaySettings,
  type GatewaySettings,
} from '@/lib/settings-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t } = useI18n()

const settings = ref<GatewaySettings | null>(null)
const isLoading = ref(false)
const isSaving = ref(false)
const fieldsUpdated = ref<string[]>([])
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

async function fetchSettings() {
  isLoading.value = true
  feedback.value = null
  try {
    settings.value = await getGatewaySettings(connection.value)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isLoading.value = false
  }
}

async function saveSettings() {
  if (!settings.value) return
  isSaving.value = true
  feedback.value = null
  try {
    const payload = { ...settings.value } as Partial<GatewaySettings> & Record<string, unknown>
    delete payload.updated_at
    const result = await updateGatewaySettings(connection.value, payload)
    fieldsUpdated.value = result.fields_updated
    setFeedback('success', t('settings.gatewaySaved'))
    setTimeout(() => { fieldsUpdated.value = [] }, 3000)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isSaving.value = false
  }
}

onMounted(fetchSettings)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight">{{ t('settings.gatewayTitle') }}</h1>
        <p class="mt-0.5 text-sm text-muted-foreground">配置模型网关的路由、超时、熔断和日志策略。</p>
      </div>
      <Button variant="outline" size="sm" :disabled="isLoading" @click="fetchSettings">
        <Settings2 :class="['mr-2 size-4', isLoading ? 'animate-spin' : '']" />
        {{ t('common.refresh') }}
      </Button>
    </div>

    <div
      v-if="feedback"
      :class="[
        'flex items-start gap-3 rounded-2xl border px-4 py-3 text-sm',
        feedback.type === 'success'
          ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
          : 'border-rose-200 bg-rose-50 text-rose-800',
      ]"
    >
      <CheckCircle2 v-if="feedback.type === 'success'" class="mt-0.5 size-4 shrink-0" />
      <AlertTriangle v-else class="mt-0.5 size-4 shrink-0" />
      <span>{{ feedback.message }}</span>
    </div>

    <div v-if="isLoading" class="py-20 text-center text-sm text-muted-foreground">
      <LoaderCircle class="mr-2 inline size-5 animate-spin" />{{ t('common.loading') }}
    </div>

    <div v-else-if="settings" class="space-y-5">
      <Card class="border-border/60 shadow-sm">
        <CardHeader>
          <CardTitle class="text-base font-medium">{{ t('settings.thinkingControl') }}</CardTitle>
          <p class="text-sm text-muted-foreground">{{ t('settings.thinkingDescription') }}</p>
        </CardHeader>
        <CardContent>
          <Select v-model="settings.thinking_mode">
            <SelectTrigger class="w-56"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="force_disable">{{ t('settings.thinkingForceDisable') }}</SelectItem>
              <SelectItem value="force_enable">{{ t('settings.thinkingForceEnable') }}</SelectItem>
              <SelectItem value="user_choice">{{ t('settings.thinkingUserChoice') }}</SelectItem>
            </SelectContent>
          </Select>
        </CardContent>
      </Card>

      <Card class="border-border/60 shadow-sm">
        <CardHeader>
          <CardTitle class="text-base font-medium">{{ t('settings.requestScheduling') }}</CardTitle>
          <p class="text-sm text-muted-foreground">{{ t('settings.requestSchedulingDescription') }}</p>
        </CardHeader>
        <CardContent class="grid gap-4 sm:grid-cols-2">
          <div class="space-y-2">
            <Label>{{ t('settings.providerSelection') }}</Label>
            <Select v-model="settings.provider_selection_mode">
              <SelectTrigger><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="load_balance">{{ t('settings.loadBalance') }}</SelectItem>
                <SelectItem value="speed_priority">{{ t('settings.speedPriority') }}</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div class="space-y-2">
            <Label>{{ t('settings.maxProviderAttempts') }}</Label>
            <Input v-model.number="settings.max_provider_attempts" type="number" min="1" max="10" />
          </div>
          <div class="space-y-2">
            <Label>{{ t('settings.maxKeyAttempts') }}</Label>
            <Input v-model.number="settings.max_key_attempts_per_provider" type="number" min="1" max="10" />
          </div>
          <div class="space-y-2">
            <Label>{{ t('settings.providerCacheTtl') }}</Label>
            <Input v-model.number="settings.provider_cache_ttl" type="number" min="5" max="600" />
          </div>
          <div class="flex items-center gap-3">
            <Switch :model-value="settings.provider_cache_enabled" @update:model-value="settings.provider_cache_enabled = $event" />
            <Label>{{ t('settings.providerCacheEnabled') }}</Label>
          </div>
          <div class="flex items-center gap-3">
            <Switch :model-value="settings.failover_enabled" @update:model-value="settings.failover_enabled = $event" />
            <Label>{{ t('settings.failoverEnabled') }}</Label>
          </div>
        </CardContent>
      </Card>

      <Card class="border-border/60 shadow-sm">
        <CardHeader>
          <CardTitle class="text-base font-medium">{{ t('settings.timeoutSettings') }}</CardTitle>
        </CardHeader>
        <CardContent class="grid gap-4 sm:grid-cols-3">
          <div class="space-y-2">
            <Label>{{ t('settings.requestTimeout') }} (s)</Label>
            <Input v-model.number="settings.request_timeout" type="number" min="10" max="600" />
          </div>
          <div class="space-y-2">
            <Label>{{ t('settings.streamTimeout') }} (s)</Label>
            <Input v-model.number="settings.stream_timeout" type="number" min="10" max="3600" />
          </div>
          <div class="space-y-2">
            <Label>{{ t('settings.connectTimeout') }} (s)</Label>
            <Input v-model.number="settings.upstream_connect_timeout" type="number" min="1" max="60" />
          </div>
        </CardContent>
      </Card>

      <Card class="border-border/60 shadow-sm">
        <CardHeader>
          <CardTitle class="text-base font-medium">{{ t('settings.circuitBreakerTitle') }}</CardTitle>
        </CardHeader>
        <CardContent class="grid gap-4 sm:grid-cols-2">
          <div class="space-y-2">
            <Label>{{ t('settings.cbFailureThreshold') }}</Label>
            <Input v-model.number="settings.cb_failure_threshold" type="number" min="1" />
          </div>
          <div class="space-y-2">
            <Label>{{ t('settings.cbRecoveryTimeout') }} (s)</Label>
            <Input v-model.number="settings.cb_recovery_timeout" type="number" min="10" />
          </div>
        </CardContent>
        <CardHeader class="pt-0"><CardTitle class="text-sm font-medium">{{ t('settings.cooldownTitle') }}</CardTitle></CardHeader>
        <CardContent class="grid gap-4 sm:grid-cols-3">
          <div class="space-y-2"><Label>{{ t('settings.cooldownAuth') }} (s)</Label><Input v-model.number="settings.cooldown_auth_error" type="number" min="0" /></div>
          <div class="space-y-2"><Label>{{ t('settings.cooldownRateLimit') }} (s)</Label><Input v-model.number="settings.cooldown_rate_limit" type="number" min="0" /></div>
          <div class="space-y-2"><Label>{{ t('settings.cooldownServer') }} (s)</Label><Input v-model.number="settings.cooldown_server_error" type="number" min="0" /></div>
          <div class="space-y-2"><Label>{{ t('settings.cooldownQuota') }} (s)</Label><Input v-model.number="settings.cooldown_quota_exhausted" type="number" min="0" /></div>
          <div class="space-y-2"><Label>{{ t('settings.cooldownTimeout') }} (s)</Label><Input v-model.number="settings.cooldown_timeout" type="number" min="0" /></div>
        </CardContent>
      </Card>

      <Card class="border-border/60 shadow-sm">
        <CardHeader>
          <CardTitle class="text-base font-medium">{{ t('settings.tokenOptimization') }}</CardTitle>
        </CardHeader>
        <CardContent class="grid gap-4 sm:grid-cols-2">
          <div class="space-y-2">
            <Label>{{ t('settings.maxTokensCap') }}</Label>
            <Input v-model.number="settings.max_tokens_cap" type="number" min="256" />
          </div>
          <div class="space-y-2">
            <Label>{{ t('settings.defaultMaxTokens') }}</Label>
            <Input v-model.number="settings.default_max_tokens" type="number" min="128" />
          </div>
          <div class="flex items-center gap-3">
            <Switch :model-value="settings.prompt_caching_enabled" @update:model-value="settings.prompt_caching_enabled = $event" />
            <Label>{{ t('settings.promptCachingEnabled') }}</Label>
          </div>
        </CardContent>
      </Card>

      <Card class="border-border/60 shadow-sm">
        <CardHeader><CardTitle class="text-base font-medium">{{ t('settings.logSettings') }}</CardTitle></CardHeader>
        <CardContent class="grid gap-4 sm:grid-cols-3">
          <div class="space-y-2">
            <Label>{{ t('settings.logLevel') }}</Label>
            <Select v-model="settings.log_level">
              <SelectTrigger><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="DEBUG">DEBUG</SelectItem>
                <SelectItem value="INFO">INFO</SelectItem>
                <SelectItem value="WARNING">WARNING</SelectItem>
                <SelectItem value="ERROR">ERROR</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div class="flex items-center gap-3">
            <Switch :model-value="settings.request_trace_enabled" @update:model-value="settings.request_trace_enabled = $event" />
            <Label>{{ t('settings.requestTraceEnabled') }}</Label>
          </div>
          <div class="flex items-center gap-3">
            <Switch :model-value="settings.log_request_body" @update:model-value="settings.log_request_body = $event" />
            <Label>{{ t('settings.logRequestBody') }}</Label>
          </div>
        </CardContent>
      </Card>

      <div class="flex items-center gap-3">
        <Button :disabled="isSaving" @click="saveSettings">
          <LoaderCircle v-if="isSaving" class="mr-2 size-4 animate-spin" />
          <Save v-else class="mr-2 size-4" />
          {{ t('common.saveChanges') }}
        </Button>
        <span v-if="fieldsUpdated.length" class="text-xs text-emerald-600">
          {{ t('settings.gatewaySavedDetails', { count: fieldsUpdated.length }) }}
        </span>
      </div>
    </div>
  </div>
</template>
