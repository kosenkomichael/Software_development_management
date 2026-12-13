<script setup lang="ts">
import { onMounted, ref } from 'vue'

const code = defineModel<string>({ required: true })
const props = defineProps<{ disabled?: boolean; autofocus?: boolean }>()
const input = ref<HTMLInputElement>()

onMounted(() => {
  if (props.autofocus) input.value?.focus()
})

function update(event: Event) {
  const field = event.target as HTMLInputElement
  const digits = field.value.replace(/[^0-9]/g, '').slice(0, 6)
  field.value = digits
  code.value = digits
}
</script>

<template>
  <input
    ref="input"
    class="app-input"
    name="telegram-code"
    type="text"
    inputmode="numeric"
    autocomplete="one-time-code"
    pattern="[0-9]{6}"
    :value="code"
    :disabled="disabled"
    required
    @input="update"
  />
</template>
