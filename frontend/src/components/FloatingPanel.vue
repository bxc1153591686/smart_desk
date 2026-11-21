<script setup lang="ts">
/**
 * 可拖动、可缩放、带窗口控制条的浮窗，用于「一边看对比、一边看原文」。
 *
 * 不用 el-dialog 的 draggable：它把窗口锁在视口内，拖到顶就停，且不能缩放。
 * 这里自己管 left/top/width/height：
 * - 标题栏拖动，允许移出视口边缘（只保证一小块可见，不会拖丢）
 * - 右下角手柄缩放，最小 360×240
 * - 双击标题栏复位居中
 * - 最小化：收成标题条，方便看被挡住的原文；点一下还原
 * - 最大化：铺满视口，再点还原回原位置/尺寸
 * - 遮罩不拦截鼠标，背景仍可滚动/点击，方便对照原文
 */
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    title?: string
    width?: number
    height?: number
    minWidth?: number
    minHeight?: number
  }>(),
  { title: '', width: 760, height: 480, minWidth: 360, minHeight: 240 },
)

const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()

const pos = reactive({ x: 0, y: 0 })
const size = reactive({ w: props.width, h: props.height })
const minimized = ref(false)
const maximized = ref(false)
let savedPos = { x: 0, y: 0 }
let savedSize = { w: props.width, h: props.height }

const panelStyle = computed(() => ({
  left: `${pos.x}px`,
  top: `${pos.y}px`,
  width: `${size.w}px`,
  height: `${size.h}px`,
}))

type DragMode = 'move' | 'resize' | null
type Edge = 'n' | 's' | 'w' | 'e' | 'nw' | 'ne' | 'sw' | 'se'
let mode: DragMode = null
let edge: Edge = 'se'
let startX = 0
let startY = 0
let startLeft = 0
let startTop = 0
let startW = 0
let startH = 0

const minW = () => Math.min(props.minWidth, startW)
const minH = () => Math.min(props.minHeight, startH)

function reset(): void {
  minimized.value = false
  maximized.value = false
  size.w = Math.min(props.width, Math.max(props.minWidth, window.innerWidth - 40))
  size.h = Math.min(props.height, Math.max(props.minHeight, window.innerHeight - 120))
  pos.x = Math.max(0, (window.innerWidth - size.w) / 2)
  pos.y = Math.max(0, (window.innerHeight - size.h) / 2)
}

watch(
  () => props.modelValue,
  (open) => {
    if (open) reset()
  },
  { immediate: true },
)

// 浮窗至少保留一截在视口内；上边可以移出视口，靠底部把手拖回来
const MIN_VISIBLE = 60

function onPointerMove(e: PointerEvent): void {
  if (!mode) return
  const dx = e.clientX - startX
  const dy = e.clientY - startY
  if (mode === 'move') {
    pos.x = Math.min(Math.max(startLeft + dx, -(size.w - MIN_VISIBLE)), window.innerWidth - MIN_VISIBLE)
    pos.y = Math.min(
      Math.max(startTop + dy, -(size.h - MIN_VISIBLE)),
      window.innerHeight - MIN_VISIBLE,
    )
  } else {
    // 八方向缩放：边只动一个维度，角同时动两个；对边固定
    if (edge.includes('e')) size.w = Math.max(minW(), Math.min(startW + dx, window.innerWidth * 2))
    if (edge.includes('w')) {
      const w = Math.max(minW(), Math.min(startW - dx, window.innerWidth * 2))
      pos.x = startLeft + (startW - w)
      size.w = w
    }
    if (edge.includes('s')) size.h = Math.max(minH(), Math.min(startH + dy, window.innerHeight * 2))
    if (edge.includes('n')) {
      const h = Math.max(minH(), Math.min(startH - dy, window.innerHeight * 2))
      pos.y = startTop + (startH - h)
      size.h = h
    }
    // 缩放后同样保证浮窗至少有一截可见
    pos.x = Math.min(Math.max(pos.x, -(size.w - MIN_VISIBLE)), window.innerWidth - MIN_VISIBLE)
    pos.y = Math.min(
      Math.max(pos.y, -(size.h - MIN_VISIBLE)),
      window.innerHeight - MIN_VISIBLE,
    )
  }
}

function stop(): void {
  mode = null
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', stop)
  window.removeEventListener('pointercancel', stop)
}

function begin(next: Exclude<DragMode, null>, e: PointerEvent, which: Edge = 'se'): void {
  if (maximized.value || minimized.value) return
  e.preventDefault()
  stop()
  // 指针捕获：鼠标拖出浏览器视口（如顶到地址栏）后仍能继续跟手，不会卡住
  ;(e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId)
  mode = next
  edge = which
  startX = e.clientX
  startY = e.clientY
  startLeft = pos.x
  startTop = pos.y
  startW = size.w
  startH = size.h
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', stop)
  window.addEventListener('pointercancel', stop)
}

function toggleMin(): void {
  if (maximized.value) toggleMax()
  if (minimized.value) {
    minimized.value = false
    pos.x = savedPos.x
    pos.y = savedPos.y
    size.w = savedSize.w
    size.h = savedSize.h
  } else {
    savedPos = { ...pos }
    savedSize = { ...size }
    minimized.value = true
    size.w = 260
    size.h = 42
  }
}

function toggleMax(): void {
  minimized.value = false
  if (maximized.value) {
    maximized.value = false
    pos.x = savedPos.x
    pos.y = savedPos.y
    size.w = savedSize.w
    size.h = savedSize.h
  } else {
    savedPos = { ...pos }
    savedSize = { ...size }
    maximized.value = true
    pos.x = 0
    pos.y = 0
    size.w = window.innerWidth
    size.h = window.innerHeight
  }
}

function close(): void {
  emit('update:modelValue', false)
}

onBeforeUnmount(stop)
</script>

<template>
  <div v-if="modelValue" class="fp-overlay">
    <div
      class="fp-panel"
      :class="{ minimized, maximized }"
      :style="panelStyle"
    >
      <div
        class="fp-header"
        @pointerdown="begin('move', $event)"
        @dblclick="maximized ? toggleMax() : reset()"
        @click="minimized && toggleMin()"
      >
        <span class="fp-title"><slot name="title">{{ title }}</slot></span>
        <span class="fp-controls" @pointerdown.stop>
          <button class="fp-btn" type="button" title="最小化" @click="toggleMin">−</button>
          <button class="fp-btn" type="button" :title="maximized ? '还原' : '最大化'" @click="toggleMax">
            {{ maximized ? '❐' : '□' }}
          </button>
          <button class="fp-btn fp-close" type="button" title="关闭" @click="close">×</button>
        </span>
      </div>
      <div v-show="!minimized" class="fp-body"><slot /></div>
      <!-- 底部把手：标题栏移出视口后仍能抓住拖回 -->
      <div
        v-if="!minimized && !maximized"
        class="fp-grip"
        title="拖动窗口（可移出顶部，用此把手拖回）"
        @pointerdown.stop="begin('move', $event)"
      >
        <span class="fp-grip-dots">⋮⋮</span>
      </div>
      <!-- 八方向缩放：四条边 + 四个角，边只缩放对应维度 -->
      <template v-if="!minimized && !maximized">
        <div class="fp-edge fp-edge-n" title="上下调整高度" @pointerdown.stop="begin('resize', $event, 'n')" />
        <div class="fp-edge fp-edge-s" title="上下调整高度" @pointerdown.stop="begin('resize', $event, 's')" />
        <div class="fp-edge fp-edge-w" title="左右调整宽度" @pointerdown.stop="begin('resize', $event, 'w')" />
        <div class="fp-edge fp-edge-e" title="左右调整宽度" @pointerdown.stop="begin('resize', $event, 'e')" />
        <div class="fp-corner fp-corner-nw" @pointerdown.stop="begin('resize', $event, 'nw')" />
        <div class="fp-corner fp-corner-ne" @pointerdown.stop="begin('resize', $event, 'ne')" />
        <div class="fp-corner fp-corner-sw" @pointerdown.stop="begin('resize', $event, 'sw')" />
        <div class="fp-corner fp-corner-se" @pointerdown.stop="begin('resize', $event, 'se')" />
      </template>
    </div>
  </div>
</template>

<style scoped>
.fp-overlay {
  position: fixed;
  inset: 0;
  z-index: 2000;
  /* 只给一点压暗提示这是浮层；不拦鼠标，靠边时仍能滚动/点击背景原文 */
  pointer-events: none;
  background: rgba(0, 0, 0, 0.04);
}

.fp-panel {
  position: absolute;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  pointer-events: auto;
  background: var(--sd-bg-card, #fff);
  border: 1px solid var(--sd-border, #e4e7ed);
  border-radius: 8px;
  box-shadow: 0 14px 40px rgba(0, 0, 0, 0.28);
}

.fp-panel.maximized {
  border-radius: 0;
}

.fp-panel.minimized {
  min-width: 260px;
}

.fp-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-shrink: 0;
  padding: 8px 10px 8px 14px;
  border-bottom: 1px solid var(--sd-border, #e4e7ed);
  cursor: move;
  user-select: none;
  font-size: 14px;
  font-weight: 600;
  color: var(--sd-text, #303133);
}

.fp-panel.minimized .fp-header {
  cursor: pointer;
  border-bottom: 0;
}

.fp-title {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.fp-controls {
  display: inline-flex;
  flex-shrink: 0;
  gap: 2px;
  cursor: default;
}

.fp-btn {
  min-width: 26px;
  height: 24px;
  border: 0;
  border-radius: 4px;
  padding: 0 4px;
  background: transparent;
  color: var(--sd-text-sub, #909399);
  font-size: 15px;
  line-height: 1;
  cursor: pointer;
}

.fp-btn:hover {
  background: var(--sd-bg, #f5f7fa);
  color: var(--el-color-primary, #409eff);
}

.fp-btn.fp-close:hover {
  color: var(--el-color-danger, #f56c6c);
}

.fp-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 12px 16px 16px;
}

/* 底部把手：浮窗顶部移出视口后，这是永远能抓到的拖动点 */
.fp-grip {
  position: absolute;
  bottom: 4px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 4;
  padding: 2px 14px;
  border-radius: 10px;
  background: var(--sd-bg, #f5f7fa);
  color: var(--sd-text-sub, #c0c4cc);
  cursor: move;
  user-select: none;
  line-height: 1;
  opacity: 0.75;
}

.fp-grip:hover {
  opacity: 1;
  color: var(--el-color-primary, #409eff);
}

.fp-grip-dots {
  font-size: 14px;
  letter-spacing: -2px;
}

/* 四条边：细长热区，鼠标移上去才显示，不挡内容 */
.fp-edge {
  position: absolute;
  z-index: 2;
  background: transparent;
}

.fp-edge:hover {
  background: var(--el-color-primary-light-8, #d9ecff);
}

.fp-edge-n {
  top: 0;
  left: 10px;
  right: 10px;
  height: 5px;
  cursor: ns-resize;
}

.fp-edge-s {
  bottom: 0;
  left: 10px;
  right: 10px;
  height: 5px;
  cursor: ns-resize;
}

.fp-edge-w {
  left: 0;
  top: 10px;
  bottom: 10px;
  width: 5px;
  cursor: ew-resize;
}

.fp-edge-e {
  right: 0;
  top: 10px;
  bottom: 10px;
  width: 5px;
  cursor: ew-resize;
}

/* 四个角：角热区盖在边上面 */
.fp-corner {
  position: absolute;
  z-index: 3;
  width: 12px;
  height: 12px;
}

.fp-corner-nw {
  top: 0;
  left: 0;
  cursor: nwse-resize;
}

.fp-corner-ne {
  top: 0;
  right: 0;
  cursor: nesw-resize;
}

.fp-corner-sw {
  bottom: 0;
  left: 0;
  cursor: nesw-resize;
}

.fp-corner-se {
  bottom: 0;
  right: 0;
  cursor: nwse-resize;
}

.fp-corner-se::after {
  content: '';
  position: absolute;
  right: 3px;
  bottom: 3px;
  width: 8px;
  height: 8px;
  border-right: 2px solid var(--sd-text-sub, #c0c4cc);
  border-bottom: 2px solid var(--sd-text-sub, #c0c4cc);
}
</style>
