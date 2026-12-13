<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useSessionStore } from '@/entities/session'
import { BaseButton } from '@/shared/ui/button'
import TelegramCodeInput from '@/shared/ui/telegram-code/TelegramCodeInput.vue'

const session = useSessionStore()
const status = ref<{ enabled: boolean; linked: boolean } | null>(null)
const link = ref('')
const code = ref('')
const pending = ref(false)
const error = ref('')

async function run(action: () => Promise<void>) {
  if (pending.value) return
  pending.value = true
  error.value = ''
  try {
    await action()
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : 'Не удалось выполнить запрос.'
  } finally {
    pending.value = false
  }
}

onMounted(() => run(async () => {
  status.value = await session.request('/telegram/link')
}))

function createLink() {
  return run(async () => {
    const result = await session.request<{ url: string }>('/telegram/link', { method: 'POST' })
    link.value = result.url
    code.value = ''
  })
}

function confirmLink() {
  return run(async () => {
    await session.request('/telegram/link/confirm', {
      method: 'POST',
      body: JSON.stringify({ code: code.value.trim() }),
    })
    status.value = { enabled: true, linked: true }
    link.value = ''
    code.value = ''
  })
}
</script>

<template>
  <section v-if="status?.enabled || status?.linked || error" class="surface telegram-connection">
    <h2 class="title-4">Telegram</h2>
    <p v-if="status?.linked" role="status">Telegram подключён.</p>
    <template v-else-if="status?.enabled">
      <BaseButton v-if="!link" :disabled="pending" @click="createLink">
        Подключить Telegram
      </BaseButton>
      <template v-else>
        <p>Откройте бота, нажмите Start и введите 6 цифр из его сообщения.</p>
        <a :href="link" target="_blank" rel="noopener noreferrer">Открыть Telegram</a>
        <form class="telegram-connection__form" @submit.prevent="confirmLink">
          <label>
            Код привязки
            <TelegramCodeInput v-model="code" :disabled="pending" />
          </label>
          <BaseButton type="submit" :disabled="pending || code.length !== 6">
            Подтвердить
          </BaseButton>
          <BaseButton type="button" variant="transparent" :disabled="pending" @click="createLink">
            Новая ссылка
          </BaseButton>
        </form>
      </template>
    </template>
    <p v-if="error" role="alert">{{ error }}</p>
  </section>
</template>

<style scoped>
.telegram-connection {
  display: grid;
  justify-items: start;
  gap: 12px;
  padding: 16px 24px;
}

.telegram-connection__form {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 12px;
}

.telegram-connection__form label {
  display: grid;
  gap: 4px;
}
</style>
