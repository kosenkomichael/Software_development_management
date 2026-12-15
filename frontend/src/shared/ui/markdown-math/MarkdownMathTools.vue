<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, shallowRef } from 'vue'

const props = defineProps<{ root?: HTMLElement }>()
interface Formula {
  host: HTMLElement
  viewport: HTMLElement
  content: HTMLElement
  overflow: boolean
  left: boolean
  right: boolean
  stop: () => void
}
const formulas = shallowRef<Formula[]>([])
let media: MediaQueryList | undefined
let observer: ResizeObserver | undefined
let disposed = false
let revision = 0
let resizeFrame: number | undefined
function onResize() {
  if (resizeFrame !== undefined) return
  resizeFrame = requestAnimationFrame(() => {
    resizeFrame = undefined
    measure()
  })
}

function measure() {
  for (const formula of formulas.value) {
    const { viewport } = formula
    const max = viewport.scrollWidth - viewport.clientWidth
    formula.overflow = viewport.clientWidth > 0 && max > 1
    formula.left = formula.overflow && viewport.scrollLeft > 1
    formula.right = formula.overflow && viewport.scrollLeft < max - 1
    viewport.tabIndex = formula.overflow ? 0 : -1
  }
  formulas.value = [...formulas.value]
}
function clear() {
  observer?.disconnect()
  if (resizeFrame !== undefined) cancelAnimationFrame(resizeFrame)
  resizeFrame = undefined
  for (const formula of formulas.value) {
    formula.stop()
    if (formula.host.parentNode) formula.host.replaceWith(formula.content)
  }
  formulas.value = []
}
async function refresh() {
  const currentRevision = ++revision
  clear()
  await nextTick()
  if (disposed || currentRevision !== revision || !media?.matches || !props.root) return
  // Keep the original KaTeX DOM and MathML intact, including inline formulas.
  const nodes = props.root.querySelectorAll<HTMLElement>(
    '.katex-display, .katex:not(.katex-display .katex)'
  )
  for (const content of nodes) {
    const host = document.createElement('span')
    host.className = `markdown-math ${content.matches('.katex-display') ? 'markdown-math--display' : 'markdown-math--inline'}`
    const viewport = document.createElement('span')
    viewport.className = 'markdown-math__viewport'
    viewport.setAttribute('role', 'group')
    viewport.setAttribute('aria-label', 'Математическая формула')
    content.replaceWith(host)
    host.append(viewport)
    viewport.append(content)
    viewport.addEventListener('scroll', measure, { passive: true })
    formulas.value.push({
      host,
      viewport,
      content,
      overflow: false,
      left: false,
      right: false,
      stop: () => viewport.removeEventListener('scroll', measure),
    })
    observer?.observe(viewport)
    observer?.observe(content)
  }
  measure()
}
onMounted(() => {
  media = window.matchMedia('(max-width: 768px)')
  media.addEventListener('change', refresh)
  observer = new ResizeObserver(onResize)
  void refresh()
  void document.fonts.ready.then(() => {
    if (!disposed) measure()
  })
})
onBeforeUnmount(() => {
  disposed = true
  media?.removeEventListener('change', refresh)
  clear()
})
defineExpose({ refresh })
</script>

<template>
  <template v-for="(formula, index) in formulas" :key="index">
    <Teleport :to="formula.host">
      <span
        v-if="formula.left"
        class="markdown-math__fade markdown-math__fade--left"
        aria-hidden="true"
      />
      <span
        v-if="formula.right"
        class="markdown-math__fade markdown-math__fade--right"
        aria-hidden="true"
      />
    </Teleport>
  </template>
</template>

<style>
@media (max-width: 768px) {
  .markdown-math {
    position: relative;
    isolation: isolate;
    max-width: 100%;
    min-width: 0;
  }
  .markdown-math--display {
    display: block;
    margin: 1em 0;
  }
  .markdown-math--inline {
    display: inline-block;
    vertical-align: middle;
  }
  .markdown-math__viewport {
    display: block;
    max-width: 100%;
    overflow-x: auto;
    overflow-y: hidden;
    scrollbar-width: none;
    -webkit-overflow-scrolling: touch;
  }
  .markdown-math__viewport::-webkit-scrollbar {
    display: none;
  }
  .markdown-math__viewport > .katex-display {
    margin: 0;
    overflow: visible !important;
  }
  .markdown-math__viewport > .katex-display > .katex {
    width: max-content;
    min-width: 100%;
  }
  /* Include equation numbers in the scrollable width instead of overlaying the expression. */
  .markdown-math__viewport > .katex-display > .katex > .katex-html > .katex-tag {
    position: static;
    display: inline-block;
    margin-left: 1em;
  }
  .markdown-math__viewport > .katex {
    display: inline-block;
    white-space: nowrap;
  }
  .markdown-math__fade {
    position: absolute;
    top: 0;
    bottom: 0;
    z-index: 1;
    width: 20px;
    pointer-events: none;
  }
  .markdown-math__fade--left {
    left: 0;
    background: radial-gradient(
      ellipse at left center,
      color-mix(in srgb, var(--color-yellow) 18%, transparent),
      transparent 75%
    );
  }
  .markdown-math__fade--right {
    right: 0;
    background: radial-gradient(
      ellipse at right center,
      color-mix(in srgb, var(--color-yellow) 18%, transparent),
      transparent 75%
    );
  }
}
</style>
