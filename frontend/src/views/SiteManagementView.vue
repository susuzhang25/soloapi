<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { AlertTriangle, CheckCircle2, Globe2, LoaderCircle, Plus, RefreshCw, ShieldCheck, Trash2 } from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import {
  createPlatformDomain,
  deletePlatformDomain,
  listSiteDomains,
  updatePlatformDomain,
  type SiteDomain,
  type SiteDomainList,
} from '@/lib/site-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')

const data = ref<SiteDomainList | null>(null)
const isLoading = ref(false)
const isSaving = ref(false)
const pendingId = ref('')
const form = ref({ domain: '', notes: '' })
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const stats = computed(() => {
  const domains = data.value?.domains ?? []
  return {
    total: domains.length,
    active: domains.filter((item) => item.status === 'active').length,
    certificates: domains.filter((item) => item.certificate.exists).length,
    platformEditable: domains.filter((item) => item.editable).length,
  }
})

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

function formatTime(value: number | null) {
  if (!value) return '-'
  return new Date(value * 1000).toLocaleString()
}

function sourceLabel(source: SiteDomain['source']) {
  const labels: Record<SiteDomain['source'], string> = {
    environment: '平台主域',
    platform_domain: '平台域名',
    product_domain: '产品绑定',
    product_subdomain: '产品二级域名',
  }
  return labels[source] ?? source
}

function statusVariant(status: string) {
  if (status === 'active') return 'default'
  if (status === 'disabled') return 'secondary'
  return 'outline'
}

function certificateLabel(item: SiteDomain) {
  if (item.certificate.error) return '读取失败'
  return item.certificate.exists ? '已签发' : '未签发'
}

async function fetchDomains() {
  isLoading.value = true
  feedback.value = null
  try {
    data.value = await listSiteDomains(connection.value)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isLoading.value = false
  }
}

async function handleCreate() {
  const domain = form.value.domain.trim()
  if (!domain) return
  isSaving.value = true
  feedback.value = null
  try {
    await createPlatformDomain(connection.value, {
      domain,
      domain_type: 'alias',
      status: 'active',
      notes: form.value.notes.trim(),
    })
    form.value = { domain: '', notes: '' }
    setFeedback('success', '平台域名已添加')
    await fetchDomains()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isSaving.value = false
  }
}

async function toggleDomain(item: SiteDomain) {
  if (!item.editable || !item.id) return
  pendingId.value = item.id
  feedback.value = null
  try {
    await updatePlatformDomain(connection.value, item.id, {
      status: item.status === 'active' ? 'disabled' : 'active',
      notes: item.notes,
    })
    await fetchDomains()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    pendingId.value = ''
  }
}

async function removeDomain(item: SiteDomain) {
  if (!item.editable || !item.id) return
  pendingId.value = item.id
  feedback.value = null
  try {
    await deletePlatformDomain(connection.value, item.id)
    setFeedback('success', '平台域名已删除')
    await fetchDomains()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    pendingId.value = ''
  }
}

onMounted(fetchDomains)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight text-slate-950">网站管理</h1>
        <p class="mt-0.5 text-sm text-slate-500">管理 Caddy 入口域名、证书状态和平台域名准入。</p>
      </div>
      <Button variant="outline" size="sm" :disabled="isLoading" @click="fetchDomains">
        <RefreshCw :class="['mr-2 size-4', isLoading ? 'animate-spin' : '']" />
        刷新
      </Button>
    </div>

    <div
      v-if="feedback"
      :class="[
        'flex items-start gap-3 rounded-lg border px-4 py-3 text-sm',
        feedback.type === 'success'
          ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
          : 'border-rose-200 bg-rose-50 text-rose-800',
      ]"
    >
      <CheckCircle2 v-if="feedback.type === 'success'" class="mt-0.5 size-4 shrink-0" />
      <AlertTriangle v-else class="mt-0.5 size-4 shrink-0" />
      <span>{{ feedback.message }}</span>
    </div>

    <div class="grid gap-4 md:grid-cols-4">
      <Card>
        <CardHeader class="pb-2"><CardTitle class="text-sm font-medium text-slate-500">域名总数</CardTitle></CardHeader>
        <CardContent class="text-2xl font-semibold">{{ stats.total }}</CardContent>
      </Card>
      <Card>
        <CardHeader class="pb-2"><CardTitle class="text-sm font-medium text-slate-500">可访问域名</CardTitle></CardHeader>
        <CardContent class="text-2xl font-semibold">{{ stats.active }}</CardContent>
      </Card>
      <Card>
        <CardHeader class="pb-2"><CardTitle class="text-sm font-medium text-slate-500">已有证书</CardTitle></CardHeader>
        <CardContent class="text-2xl font-semibold">{{ stats.certificates }}</CardContent>
      </Card>
      <Card>
        <CardHeader class="pb-2"><CardTitle class="text-sm font-medium text-slate-500">平台域名</CardTitle></CardHeader>
        <CardContent class="text-2xl font-semibold">{{ stats.platformEditable }}</CardContent>
      </Card>
    </div>

    <Card>
      <CardHeader>
        <CardTitle class="flex items-center gap-2 text-base">
          <Plus class="size-4" />
          添加平台域名
        </CardTitle>
      </CardHeader>
      <CardContent>
        <form class="grid gap-4 md:grid-cols-[minmax(220px,1fr)_minmax(220px,1fr)_auto]" @submit.prevent="handleCreate">
          <div class="space-y-2">
            <Label>域名</Label>
            <Input v-model="form.domain" placeholder="app.example.com" autocomplete="off" />
          </div>
          <div class="space-y-2">
            <Label>备注</Label>
            <Input v-model="form.notes" placeholder="平台备用入口" autocomplete="off" />
          </div>
          <div class="flex items-end">
            <Button type="submit" :disabled="isSaving || !form.domain.trim()">
              <LoaderCircle v-if="isSaving" class="mr-2 size-4 animate-spin" />
              <Plus v-else class="mr-2 size-4" />
              添加
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>

    <Card>
      <CardHeader>
        <CardTitle class="flex items-center gap-2 text-base">
          <Globe2 class="size-4" />
          Caddy 管理域名
        </CardTitle>
        <p v-if="data" class="text-xs text-slate-500">证书目录：{{ data.certificate_path }}</p>
      </CardHeader>
      <CardContent>
        <div v-if="isLoading" class="py-16 text-center text-sm text-slate-500">
          <LoaderCircle class="mr-2 inline size-5 animate-spin" />加载中
        </div>
        <Table v-else>
          <TableHeader>
            <TableRow>
              <TableHead>域名</TableHead>
              <TableHead>来源</TableHead>
              <TableHead>状态</TableHead>
              <TableHead>证书</TableHead>
              <TableHead>到期时间</TableHead>
              <TableHead>备注</TableHead>
              <TableHead class="text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            <TableRow v-for="item in data?.domains ?? []" :key="`${item.source}-${item.domain}`">
              <TableCell>
                <div class="flex items-center gap-2">
                  <ShieldCheck v-if="item.certificate.exists" class="size-4 text-emerald-600" />
                  <Globe2 v-else class="size-4 text-slate-400" />
                  <span class="font-mono text-sm">{{ item.domain }}</span>
                </div>
              </TableCell>
              <TableCell>{{ sourceLabel(item.source) }}</TableCell>
              <TableCell><Badge :variant="statusVariant(item.status)">{{ item.status }}</Badge></TableCell>
              <TableCell>
                <Badge :variant="item.certificate.exists ? 'default' : 'secondary'">{{ certificateLabel(item) }}</Badge>
              </TableCell>
              <TableCell>{{ formatTime(item.certificate.not_after) }}</TableCell>
              <TableCell class="max-w-[220px] truncate text-slate-500">{{ item.notes || '-' }}</TableCell>
              <TableCell>
                <div v-if="item.editable" class="flex justify-end gap-1">
                  <Button variant="ghost" size="sm" :disabled="pendingId === item.id" @click="toggleDomain(item)">
                    {{ item.status === 'active' ? '停用' : '启用' }}
                  </Button>
                  <Button variant="ghost" size="icon-sm" :disabled="pendingId === item.id" @click="removeDomain(item)">
                    <Trash2 class="size-4" />
                  </Button>
                </div>
                <div v-else class="text-right text-xs text-slate-400">-</div>
              </TableCell>
            </TableRow>
            <TableRow v-if="!isLoading && !(data?.domains ?? []).length">
              <TableCell colspan="7" class="h-20 text-center text-slate-500">暂无域名</TableCell>
            </TableRow>
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  </div>
</template>
