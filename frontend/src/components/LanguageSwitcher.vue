<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { Languages } from 'lucide-vue-next'
import { watch } from 'vue'
import { useI18n } from 'vue-i18n'

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import type { SupportedLocale } from '@/i18n'

const { locale, t } = useI18n()
const storedLocale = useStorage<SupportedLocale>('soloapi.admin.locale', 'zh-CN')

watch(
  storedLocale,
  (value) => {
    locale.value = value
    document.documentElement.lang = value
  },
  { immediate: true },
)
</script>

<template>
  <Select v-model="storedLocale">
    <SelectTrigger class="h-9 w-[132px] border-sidebar-border bg-sidebar-accent/70 text-sidebar-foreground/80">
      <Languages class="size-4" />
      <SelectValue :placeholder="t('layout.language')" />
    </SelectTrigger>
    <SelectContent>
      <SelectItem value="zh-CN">{{ t('layout.chinese') }}</SelectItem>
      <SelectItem value="en-US">{{ t('layout.english') }}</SelectItem>
    </SelectContent>
  </Select>
</template>
