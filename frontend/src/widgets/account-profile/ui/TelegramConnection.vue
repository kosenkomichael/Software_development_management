<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useSessionStore, type TelegramChallenge } from '@/entities/session'
import { ApiError } from '@/shared/api'
import { BaseButton } from '@/shared/ui/button'
import TelegramCodeInput from '@/shared/ui/telegram-code/TelegramCodeInput.vue'

const session = useSessionStore()
const status = ref<{ enabled: boolean; linked: boolean } | null>(null)
const link = ref('')
const code = ref('')
const unlinkChallenge = ref<TelegramChallenge | null>(null)
const pending = ref(false)
const error = ref('')
const unlinked = ref(false)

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

onMounted(() =>
  run(async () => {
    status.value = await session.request('/telegram/link')
  })
)

function createLink() {
  return run(async () => {
    unlinked.value = false
    const result = await session.request<{ url: string }>('/telegram/link', { method: 'POST' })
    link.value = result.url
    code.value = ''
  })
}

function startUnlink() {
  return run(async () => {
    unlinkChallenge.value = await session.request<TelegramChallenge>('/telegram/unlink', {
      method: 'POST',
    })
    code.value = ''
  })
}

function cancelUnlink() {
  unlinkChallenge.value = null
  code.value = ''
  error.value = ''
}

function confirmUnlink() {
  const challenge = unlinkChallenge.value
  if (!challenge) return
  return run(async () => {
    try {
      await session.request('/telegram/unlink/confirm', {
        method: 'POST',
        body: JSON.stringify({ challenge_id: challenge.challenge_id, code: code.value }),
      })
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 410) cancelUnlink()
      throw reason
    }
    if (status.value) status.value.linked = false
    cancelUnlink()
    unlinked.value = true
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
  <section
    v-if="status?.enabled || status?.linked || error || unlinked"
    class="surface telegram-connection"
  >
    <h2 class="title-4">Telegram</h2>
    <template v-if="status?.linked">
      <p role="status">Telegram подключён.</p>
      <BaseButton
        v-if="!unlinkChallenge"
        variant="transparent"
        :disabled="pending"
        @click="startUnlink"
      >
        Отвязать Telegram
      </BaseButton>
      <template v-else>
        <p>
          После отвязки бот потеряет доступ к библиотеке, а вход и смена пароля больше не будут
          требовать кода из Telegram.
        </p>
        <form class="telegram-connection__form" @submit.prevent="confirmUnlink">
          <label>
            Код отвязки из Telegram
            <TelegramCodeInput v-model="code" :disabled="pending" autofocus />
          </label>
          <BaseButton type="submit" :disabled="pending || code.length !== 6">
            Подтвердить отвязку
          </BaseButton>
          <BaseButton type="button" variant="transparent" :disabled="pending" @click="cancelUnlink">
            Отмена
          </BaseButton>
        </form>
      </template>
    </template>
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
    <p v-if="unlinked" role="status">Telegram отвязан.</p>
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
