<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { AlertTriangle, Eye, LoaderCircle, Play, RefreshCw, Search } from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import UseModelDialog from '@/components/UseModelDialog.vue'
import { Input } from '@/components/ui/input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { modelProviderRefs } from '@/lib/model-provider-display'
import { displayProviderName } from '@/lib/provider-display'
import { listUserModels, listMyKeys, type UserModelRecord, type UserApiKey } from '@/lib/user-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t } = useI18n()

const allModels = ref<UserModelRecord[]>([])
const isLoading = ref(false)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)
const searchQuery = ref('')

const useModelId = ref('')
const useDialogOpen = ref(false)
const useKeys = ref<{ id: string; name: string | null; key_value: string | null }[]>([])

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const filteredModels = computed(() => {
  const keyword = searchQuery.value.trim().toLowerCase()
  if (!keyword) return allModels.value
  return allModels.value.filter(
    (m) =>
      m.model_id.toLowerCase().includes(keyword) ||
      modelProviderRefs(m).some((p) => displayProviderName(p.name, p.id).toLowerCase().includes(keyword)),
  )
})

const stats = computed(() => ({
  total: allModels.value.length,
  active: allModels.value.filter((m) => m.is_active).length,
}))

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

async function fetchModels() {
  isLoading.value = true
  feedback.value = null
  try {
    allModels.value = await listUserModels(connection.value)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isLoading.value = false
  }
}

async function openUseDialog(item: UserModelRecord) {
  useModelId.value = item.model_id
  try {
    const keys = await listMyKeys(connection.value)
    useKeys.value = keys.map((k: UserApiKey) => ({ id: k.id, name: k.name, key_value: k.key_value }))
  } catch {
    useKeys.value = []
  }
  useDialogOpen.value = true
}

function fmtCost(val: string | number): string {
  return Number(val).toFixed(2)
}

function fmtCtx(n: number | null): string {
  if (!n) return '—'
  return `${(n / 1000).toFixed(0)}K`
}

onMounted(fetchModels)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight">{{ t('user.models.title') }}</h1>
        <p class="mt-0.5 text-sm text-muted-foreground">{{ t('user.models.description') }}</p>
      </div>
      <div class="flex items-center gap-6 text-sm">
        <div class="text-center">
          <div class="text-lg font-semibold">{{ stats.total }}</div>
          <div class="text-xs text-muted-foreground">{{ t('user.models.totalModels') }}</div>
        </div>
        <div class="text-center">
          <div class="text-lg font-semibold text-emerald-600">{{ stats.active }}</div>
          <div class="text-xs text-muted-foreground">{{ t('common.enabled') }}</div>
        </div>
      </div>
    </div>

    <Card class="border-border/60 shadow-sm">
      <CardHeader class="space-y-4">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <CardTitle class="text-base font-medium">{{ t('user.models.cardTitle') }}</CardTitle>
          <Button variant="outline" size="sm" @click="fetchModels">
            <RefreshCw class="mr-2 size-4" />
            {{ t('common.refresh') }}
          </Button>
        </div>

        <div class="relative">
          <Search class="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input v-model="searchQuery" class="pl-9" :placeholder="t('user.models.searchPlaceholder')" />
        </div>

        <div
          v-if="feedback"
          :class="[
            'flex items-start gap-3 rounded-2xl border px-4 py-3 text-sm',
            feedback.type === 'error'
              ? 'border-rose-200 bg-rose-50 text-rose-800'
              : 'border-emerald-200 bg-emerald-50 text-emerald-800',
          ]"
        >
          <AlertTriangle class="mt-0.5 size-4 shrink-0" />
          <span>{{ feedback.message }}</span>
        </div>
      </CardHeader>

      <CardContent>
        <div class="w-full overflow-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{{ t('common.model') }}</TableHead>
                <TableHead>{{ t('pricing.providers') }}</TableHead>
                <TableHead>{{ t('common.input') }} ($/M)</TableHead>
                <TableHead>{{ t('common.output') }} ($/M)</TableHead>
                <TableHead>{{ t('common.cacheRead') }} ($/M)</TableHead>
                <TableHead>{{ t('common.cacheCreate') }} ($/M)</TableHead>
                <TableHead>{{ t('pricing.context') }}</TableHead>
                <TableHead>{{ t('pricing.capability') }}</TableHead>
                <TableHead>{{ t('common.status') }}</TableHead>
                <TableHead class="text-right">{{ t('common.actions') }}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="item in filteredModels" :key="item.model_id">
                <TableCell class="align-top font-mono text-sm font-medium">
                  <div class="flex items-center gap-2">
                    {{ item.model_id }}
                    <Eye v-if="item.supports_vision" class="size-4 text-blue-500" />
                  </div>
                </TableCell>
                <TableCell class="align-top">
                  <div class="flex flex-wrap gap-1">
                    <Badge v-for="prov in modelProviderRefs(item)" :key="prov.id" variant="secondary" class="text-[10px]">
                      {{ displayProviderName(prov.name, prov.id) }}
                    </Badge>
                    <span v-if="!modelProviderRefs(item).length" class="text-xs text-muted-foreground">—</span>
                  </div>
                </TableCell>
                <TableCell class="align-top font-mono text-sm">{{ fmtCost(item.input_cost_per_million) }}</TableCell>
                <TableCell class="align-top font-mono text-sm">{{ fmtCost(item.output_cost_per_million) }}</TableCell>
                <TableCell class="align-top font-mono text-sm">{{ fmtCost(item.cache_read_cost_per_million) }}</TableCell>
                <TableCell class="align-top font-mono text-sm">{{ fmtCost(item.cache_creation_cost_per_million) }}</TableCell>
                <TableCell class="align-top whitespace-nowrap text-xs text-muted-foreground">{{ fmtCtx(item.context_length) }}</TableCell>
                <TableCell class="align-top">
                  <div class="flex flex-wrap gap-1">
                    <Badge v-if="item.supports_streaming" variant="secondary" class="text-[10px]">{{ t('common.stream') }}</Badge>
                    <Badge v-if="item.supports_vision" variant="secondary" class="text-[10px]">{{ t('pricing.vision') }}</Badge>
                    <Badge v-if="item.supports_function_calling" variant="secondary" class="text-[10px]">{{ t('pricing.functionCalling') }}</Badge>
                    <Badge v-if="item.supports_json_mode" variant="secondary" class="text-[10px]">JSON</Badge>
                    <span v-if="!item.supports_streaming && !item.supports_vision && !item.supports_function_calling && !item.supports_json_mode" class="text-xs text-muted-foreground">—</span>
                  </div>
                </TableCell>
                <TableCell class="align-top">
                  <span
                    :class="[
                      'inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium',
                      item.is_active ? 'bg-emerald-100 text-emerald-700' : 'bg-rose-100 text-rose-700',
                    ]"
                  >
                    {{ item.is_active ? t('common.enabled') : t('common.disabled') }}
                  </span>
                </TableCell>
                <TableCell class="text-right align-top">
                  <Button variant="default" size="sm" @click="openUseDialog(item)">
                    <Play class="mr-2 size-3" /> {{ t('useModel.btn') }}
                  </Button>
                </TableCell>
              </TableRow>

              <TableRow v-if="!isLoading && !filteredModels.length">
                <TableCell colspan="10" class="py-14 text-center text-sm text-muted-foreground">
                  {{ searchQuery ? t('pricing.noMatches') : t('user.models.noModels') }}
                </TableCell>
              </TableRow>

              <TableRow v-if="isLoading">
                <TableCell colspan="10" class="py-14 text-center text-sm text-muted-foreground">
                  <LoaderCircle class="mr-2 inline size-4 animate-spin" />
                  {{ t('common.loading') }}
                </TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </div>
      </CardContent>
    </Card>

    <UseModelDialog
      :open="useDialogOpen"
      :model-id="useModelId"
      :keys="useKeys"
      @update:open="useDialogOpen = $event"
    />
  </div>
</template>
