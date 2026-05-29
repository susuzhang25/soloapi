<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { Check, Copy } from 'lucide-vue-next'
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { copyTextToClipboard } from '@/lib/clipboard'

type Protocol = 'openai' | 'anthropic'

interface KeyOption {
  id: string
  name: string | null
  key_value: string | null
}

const props = defineProps<{
  open: boolean
  modelId: string
  keys: KeyOption[]
}>()

const emit = defineEmits<{ 'update:open': [value: boolean] }>()

const { t } = useI18n()
const adminBaseUrl = useStorage('soloapi.admin.base-url', '')

const protocol = ref<Protocol>('openai')
const selectedKeyId = ref<string>('')
const copiedField = ref<string | null>(null)
const copyError = ref<string | null>(null)
const codeBlockEl = ref<HTMLElement | null>(null)

watch(() => props.open, (v) => {
  if (v && props.keys.length) {
    selectedKeyId.value = props.keys[0].id
  }
})

const selectedKey = computed(() => props.keys.find((k) => k.id === selectedKeyId.value))

const apiKey = computed(() => selectedKey.value?.key_value || 'sk-solo-xxx')

const apiBaseUrl = computed(() => {
  const stored = adminBaseUrl.value.trim().replace(/\/+$/, '')
  if (stored) return stored

  // In development the frontend runs on :5173 (Vite) while the backend is on
  // :8000. window.location.origin would give the Vite port, which is wrong for
  // API clients — they need to talk directly to the backend.
  // In production both are served from the same origin, so origin is correct.
  const origin = window.location.origin
  const devPort = '5173'
  const backendPort = '8000'
  if (origin.includes(`:${devPort}`)) {
    return origin.replace(`:${devPort}`, `:${backendPort}`)
  }
  return origin
})

const openaiBaseUrl = computed(() => `${apiBaseUrl.value}/v1`)
const anthropicBaseUrl = computed(() => apiBaseUrl.value)

const codeLang = ref<'python' | 'nodejs'>('python')

async function copy(text: string, field: string) {
  copyError.value = null
  try {
    await copyTextToClipboard(text)
    copiedField.value = field
    setTimeout(() => { copiedField.value = null }, 1500)
  } catch (error) {
    copiedField.value = null
    if (field === 'code') {
      selectCodeBlock()
      copyError.value = '浏览器不允许自动复制，已选中代码，请按 Ctrl+C。'
    } else {
      copyError.value = error instanceof Error ? error.message : 'Copy failed'
    }
  }
}

const copied = (field: string) => copiedField.value === field

function selectCodeBlock() {
  const target = codeBlockEl.value
  if (!target) return

  const range = document.createRange()
  range.selectNodeContents(target)
  const selection = window.getSelection()
  selection?.removeAllRanges()
  selection?.addRange(range)
}

const pythonOpenai = computed(() => `from openai import OpenAI

client = OpenAI(
    api_key="${apiKey.value}",
    base_url="${openaiBaseUrl.value}",
)

response = client.chat.completions.create(
    model="${props.modelId}",
    messages=[
        {"role": "user", "content": "Hello!"}
    ],
)

print(response.choices[0].message.content)`)

const nodejsOpenai = computed(() => `import OpenAI from "openai";

const client = new OpenAI({
  apiKey: "${apiKey.value}",
  baseURL: "${openaiBaseUrl.value}",
});

const response = await client.chat.completions.create({
  model: "${props.modelId}",
  messages: [{ role: "user", content: "Hello!" }],
});

console.log(response.choices[0].message.content);`)

const pythonAnthropic = computed(() => `import anthropic

client = anthropic.Anthropic(
    api_key="${apiKey.value}",
    base_url="${anthropicBaseUrl.value}",
)

message = client.messages.create(
    model="${props.modelId}",
    max_tokens=1024,
    messages=[
        {"role": "user", "content": "Hello!"}
    ],
)

print(message.content[0].text)`)

const nodejsAnthropic = computed(() => `import Anthropic from "@anthropic-ai/sdk";

const client = new Anthropic({
  apiKey: "${apiKey.value}",
  baseURL: "${anthropicBaseUrl.value}",
});

const message = await client.messages.create({
  model: "${props.modelId}",
  max_tokens: 1024,
  messages: [{ role: "user", content: "Hello!" }],
});

console.log(message.content[0].text);`)

const codeBlock = computed(() => {
  if (protocol.value === 'openai') {
    return codeLang.value === 'python' ? pythonOpenai.value : nodejsOpenai.value
  }
  return codeLang.value === 'python' ? pythonAnthropic.value : nodejsAnthropic.value
})
</script>

<template>
  <Dialog :open="open" @update:open="emit('update:open', $event)">
    <DialogContent class="sm:max-w-2xl max-h-[85vh] overflow-y-auto">
      <DialogHeader>
        <DialogTitle>{{ t('useModel.title') }} - {{ modelId }}</DialogTitle>
        <DialogDescription>{{ t('useModel.codeExample') }}</DialogDescription>
      </DialogHeader>

      <!-- Protocol tabs -->
      <div class="flex gap-1 rounded-lg bg-muted p-1">
        <button
          :class="[
            'flex-1 rounded-md px-3 py-1.5 text-sm font-medium transition-colors',
            protocol === 'openai'
              ? 'bg-white text-foreground shadow-sm'
              : 'text-muted-foreground hover:text-foreground',
          ]"
          @click="protocol = 'openai'"
        >
          OpenAI Compatible
        </button>
        <button
          :class="[
            'flex-1 rounded-md px-3 py-1.5 text-sm font-medium transition-colors',
            protocol === 'anthropic'
              ? 'bg-white text-foreground shadow-sm'
              : 'text-muted-foreground hover:text-foreground',
          ]"
          @click="protocol = 'anthropic'"
        >
          Anthropic Compatible
        </button>
      </div>

      <!-- Config section -->
      <div class="space-y-3">
        <!-- API Key selector -->
        <div class="flex items-center gap-2">
          <label class="w-24 shrink-0 text-sm font-medium text-muted-foreground">API Key</label>
          <div class="flex flex-1 items-center gap-2">
            <Select v-model="selectedKeyId">
              <SelectTrigger class="flex-1">
                <SelectValue :placeholder="t('useModel.selectKey')" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem v-for="k in keys" :key="k.id" :value="k.id">
                  {{ k.name || k.id.slice(0, 8) }}
                </SelectItem>
              </SelectContent>
            </Select>
            <Button variant="outline" size="icon" class="shrink-0 size-9" @click="copy(apiKey, 'apikey')">
              <Check v-if="copied('apikey')" class="size-4 text-emerald-500" />
              <Copy v-else class="size-4" />
            </Button>
          </div>
        </div>

        <!-- API URL -->
        <div class="flex items-center gap-2">
          <label class="w-24 shrink-0 text-sm font-medium text-muted-foreground">Base URL</label>
          <div class="flex flex-1 items-center gap-2">
            <code class="flex-1 truncate rounded bg-muted px-3 py-2 text-sm font-mono">
              {{ protocol === 'openai' ? openaiBaseUrl : anthropicBaseUrl }}
            </code>
            <Button variant="outline" size="icon" class="shrink-0 size-9" @click="copy(protocol === 'openai' ? openaiBaseUrl : anthropicBaseUrl, 'baseurl')">
              <Check v-if="copied('baseurl')" class="size-4 text-emerald-500" />
              <Copy v-else class="size-4" />
            </Button>
          </div>
        </div>

        <!-- Model name -->
        <div class="flex items-center gap-2">
          <label class="w-24 shrink-0 text-sm font-medium text-muted-foreground">{{ t('common.model') }}</label>
          <div class="flex flex-1 items-center gap-2">
            <code class="flex-1 truncate rounded bg-muted px-3 py-2 text-sm font-mono">
              {{ modelId }}
            </code>
            <Button variant="outline" size="icon" class="shrink-0 size-9" @click="copy(modelId, 'model')">
              <Check v-if="copied('model')" class="size-4 text-emerald-500" />
              <Copy v-else class="size-4" />
            </Button>
          </div>
        </div>
      </div>

      <!-- Code example -->
      <div class="space-y-2">
        <div class="flex items-center justify-between">
          <span class="text-sm font-medium">{{ t('useModel.codeExample') }}</span>
          <div class="flex gap-1 rounded-md bg-muted p-0.5">
            <button
              :class="[
                'rounded px-2.5 py-1 text-xs font-medium transition-colors',
                codeLang === 'python' ? 'bg-white shadow-sm' : 'text-muted-foreground',
              ]"
              @click="codeLang = 'python'"
            >
              Python
            </button>
            <button
              :class="[
                'rounded px-2.5 py-1 text-xs font-medium transition-colors',
                codeLang === 'nodejs' ? 'bg-white shadow-sm' : 'text-muted-foreground',
              ]"
              @click="codeLang = 'nodejs'"
            >
              Node.js
            </button>
          </div>
        </div>
        <div class="relative">
          <pre ref="codeBlockEl" class="overflow-x-auto rounded-lg bg-zinc-900 p-4 text-sm leading-relaxed text-zinc-100"><code>{{ codeBlock }}</code></pre>
          <Button
            variant="secondary"
            size="sm"
            class="absolute right-2 top-2"
            @click="copy(codeBlock, 'code')"
          >
            <Check v-if="copied('code')" class="mr-1 size-3 text-emerald-500" />
            <Copy v-else class="mr-1 size-3" />
            {{ copied('code') ? t('common.copied') : t('common.copy') }}
          </Button>
        </div>
        <p v-if="copyError" class="text-xs text-rose-600">{{ copyError }}</p>
      </div>
    </DialogContent>
  </Dialog>
</template>
