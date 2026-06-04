<script setup lang="ts">
/**
 * Reusable confirmation dialog — replaces every ``window.confirm()`` call.
 *
 * Usage:
 *   <ConfirmDialog
 *     :open="confirmOpen"
 *     title="Delete provider"
 *     description="This cannot be undone."
 *     confirm-label="Delete"
 *     variant="destructive"
 *     :loading="isDeleting"
 *     @confirm="doDelete"
 *     @cancel="confirmOpen = false"
 *   />
 */
import { AlertTriangle, LoaderCircle } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

withDefaults(
  defineProps<{
    open: boolean
    title: string
    description?: string
    confirmLabel?: string
    cancelLabel?: string
    /** 'destructive' renders the confirm button in red */
    variant?: 'destructive' | 'default'
    loading?: boolean
    disabled?: boolean
  }>(),
  {
    description: '',
    confirmLabel: 'Confirm',
    cancelLabel: 'Cancel',
    variant: 'default',
    loading: false,
    disabled: false,
  },
)

const emit = defineEmits<{
  confirm: []
  cancel: []
}>()
</script>

<template>
  <Dialog :open="open" @update:open="(v) => !v && emit('cancel')">
    <DialogContent class="sm:max-w-md" :show-close-button="false">
      <DialogHeader>
        <DialogTitle class="flex items-center gap-2.5">
          <span
            v-if="variant === 'destructive'"
            class="flex size-9 shrink-0 items-center justify-center rounded-full bg-rose-100"
          >
            <AlertTriangle class="size-5 text-rose-600" />
          </span>
          {{ title }}
        </DialogTitle>
        <DialogDescription v-if="description" class="text-sm text-muted-foreground">
          {{ description }}
        </DialogDescription>
      </DialogHeader>

      <slot />

      <DialogFooter class="mt-2 gap-2 sm:gap-2">
        <Button
          variant="outline"
          class="flex-1 sm:flex-none"
          :disabled="loading"
          @click="emit('cancel')"
        >
          {{ cancelLabel }}
        </Button>
        <Button
          :variant="variant === 'destructive' ? 'destructive' : 'default'"
          class="flex-1 sm:flex-none"
          :disabled="loading || disabled"
          @click="emit('confirm')"
        >
          <LoaderCircle v-if="loading" class="mr-2 size-4 animate-spin" />
          {{ confirmLabel }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
