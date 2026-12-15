<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { Ellipsis, Pencil, Star, Trash2 } from 'lucide-vue-next'
import { useSessionStore } from '@/entities/session'
import { createMaterialApi, type Material } from '@/entities/material'
import PublishMaterial from './PublishMaterial.vue'
import { BaseButton } from '@/shared/ui/button'

const props = defineProps<{ material: Material; mobileCompact?: boolean }>()
const emit = defineEmits<{ updated: [material: Material]; deleted: [] }>()
const api = createMaterialApi(useSessionStore().request)
const mode = ref<'rename' | 'delete' | null>(null)
const name = ref('')
const menu = ref<HTMLDetailsElement>()
function closeMenu() {
  if (menu.value) menu.value.open = false
}
function confirmDelete() {
  closeMenu()
  mode.value = 'delete'
  error.value = ''
}
const pending = ref(false)
const error = ref('')
let disposed = false
onBeforeUnmount(() => {
  disposed = true
})
function rename() {
  closeMenu()
  name.value = props.material.original_filename
  error.value = ''
  mode.value = 'rename'
}
async function update(change: { original_filename?: string; is_favorite?: boolean }) {
  if (pending.value) return
  pending.value = true
  error.value = ''
  try {
    const updated = await api.update(props.material.id, change)
    if (!disposed) {
      emit('updated', { ...updated, download_url: props.material.download_url })
      mode.value = null
    }
  } catch (reason) {
    if (!disposed)
      error.value = reason instanceof Error ? reason.message : 'Не удалось сохранить изменения.'
  } finally {
    if (!disposed) pending.value = false
  }
}
async function remove() {
  if (pending.value) return
  pending.value = true
  error.value = ''
  try {
    await api.remove(props.material.id)
    if (!disposed) emit('deleted')
  } catch (reason) {
    if (!disposed)
      error.value = reason instanceof Error ? reason.message : 'Не удалось удалить материал.'
  } finally {
    if (!disposed) pending.value = false
  }
}
</script>
<template>
  <div class="material-actions" :class="{ 'material-actions--compact': mobileCompact }">
    <div class="material-actions__buttons">
      <BaseButton
        class="material-actions__favorite"
        :aria-label="material.is_favorite ? 'Убрать из избранного' : 'В избранное'"
        variant="transparent"
        :disabled="pending"
        :aria-pressed="!!material.is_favorite"
        @click="update({ is_favorite: !material.is_favorite })"
      >
        <template #icon-left
          ><Star :fill="material.is_favorite ? 'currentColor' : 'none'"
        /></template>
        <span class="material-actions__favorite-label">{{
          material.is_favorite ? 'Убрать из избранного' : 'В избранное'
        }}</span>
      </BaseButton>
      <BaseButton
        class="material-actions__desktop"
        variant="transparent"
        :disabled="pending"
        @click="rename"
        ><template #icon-left><Pencil /></template>Переименовать</BaseButton
      >
      <BaseButton
        variant="transparent"
        :disabled="pending"
        class="material-actions__desktop"
        @click="confirmDelete"
        ><template #icon-left><Trash2 /></template>Удалить</BaseButton
      >
    </div>
    <details
      v-if="mobileCompact"
      ref="menu"
      class="material-actions__menu"
      @keydown.esc="closeMenu"
    >
      <summary class="surface" aria-label="Дополнительные действия">
        <Ellipsis :size="20" />
      </summary>
      <div class="surface material-actions__dropdown">
        <button type="button" :disabled="pending" @click="rename">
          <Pencil :size="18" />Переименовать
        </button>
        <button type="button" :disabled="pending" @click="confirmDelete">
          <Trash2 :size="18" />Удалить
        </button>
      </div>
    </details>
    <form
      v-if="mode === 'rename'"
      class="material-actions__form"
      @submit.prevent="update({ original_filename: name.trim() })"
    >
      <label class="app-field text-3"
        >Название материала<input
          v-model="name"
          class="app-input"
          maxlength="255"
          required
          :disabled="pending"
      /></label>
      <div class="material-actions__buttons">
        <BaseButton type="submit" :loading="pending" :disabled="!name.trim()">Сохранить</BaseButton
        ><BaseButton variant="transparent" :disabled="pending" @click="mode = null"
          >Отмена</BaseButton
        >
      </div>
    </form>
    <div v-if="mode === 'delete'" class="notice material-actions__form">
      <p class="text-2">Удалить «{{ material.original_filename }}» из библиотеки?</p>
      <p class="text-3 muted">Материал, конспект, тесты и история прохождений станут недоступны.</p>
      <div class="material-actions__buttons">
        <BaseButton :loading="pending" @click="remove">Удалить материал</BaseButton
        ><BaseButton variant="transparent" :disabled="pending" @click="mode = null"
          >Отмена</BaseButton
        >
      </div>
    </div>
    <PublishMaterial
      v-if="material.status === 'done'"
      :material-id="material.id"
      :mobile-compact="mobileCompact"
    />
    <p v-if="error" class="text-3 danger" role="alert">{{ error }}</p>
  </div>
</template>
<style scoped>
.material-actions__menu {
  display: none;
}
.material-actions,
.material-actions__form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.material-actions__buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}
@media (max-width: 768px) {
  .material-actions--compact {
    display: grid;
    grid-template-columns: 44px minmax(0, 1fr) 44px;
    gap: 8px;
    align-items: start;
  }
  .material-actions--compact > .material-actions__buttons {
    display: contents;
  }
  .material-actions--compact .material-actions__desktop,
  .material-actions--compact .material-actions__favorite-label {
    display: none;
  }
  .material-actions--compact .material-actions__favorite {
    grid-column: 1;
    grid-row: 1;
    width: 44px;
    min-height: 44px;
    height: 44px;
    padding: 0;
    gap: 0;
    border-radius: 12px;
  }
  .material-actions--compact .material-actions__favorite :deep(.base-button__label) {
    display: none;
  }
  .material-actions--compact .material-actions__favorite[aria-pressed='true'] {
    color: var(--color-yellow);
  }
  .material-actions--compact :deep(.publication--compact) {
    grid-column: 2;
    grid-row: 1;
  }
  .material-actions__menu {
    display: block;
    position: relative;
    grid-column: 3;
    grid-row: 1;
  }
  .material-actions__menu summary {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 44px;
    height: 44px;
    border-radius: 12px;
    list-style: none;
    cursor: pointer;
  }
  .material-actions__menu summary::-webkit-details-marker {
    display: none;
  }
  .material-actions__dropdown {
    position: absolute;
    z-index: 5;
    top: 48px;
    right: 0;
    width: 200px;
    padding: 4px;
    border-radius: 12px;
  }
  .material-actions__dropdown button {
    display: flex;
    align-items: center;
    gap: 8px;
    min-height: 44px;
    width: 100%;
    padding: 8px;
    border: 0;
    border-radius: 12px;
    background: transparent;
    color: var(--color-text-primary);
    font-size: 13px;
  }
  .material-actions__dropdown button:hover {
    background: var(--color-active);
  }
  .material-actions--compact > .material-actions__form,
  .material-actions--compact > [role='alert'] {
    grid-column: 1 / -1;
    overflow-wrap: anywhere;
    min-width: 0;
  }
}
</style>
