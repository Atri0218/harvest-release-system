<script setup lang="ts">
import type { Component } from 'vue'

defineProps<{
  label: string
  value: string | number
  note: string
  icon: Component
  tone?: 'green' | 'amber' | 'blue' | 'red'
}>()
</script>

<template>
  <div class="metric-card" :class="`metric-card--${tone || 'green'}`">
    <div class="metric-card__top">
      <span>{{ label }}</span>
      <div class="metric-card__icon">
        <component :is="icon" />
      </div>
    </div>
    <strong class="tabular">{{ value }}</strong>
    <p>{{ note }}</p>
  </div>
</template>

<style scoped>
.metric-card {
  min-width: 0;
  padding: 20px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: #fff;
}

.metric-card__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--muted);
  font-size: 13px;
}

.metric-card__icon {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border-radius: 10px;
  color: var(--brand);
  background: var(--brand-soft);
}

.metric-card__icon :deep(svg) {
  width: 17px;
  height: 17px;
}

strong {
  display: block;
  margin: 18px 0 5px;
  color: #1a2f26;
  font-size: 30px;
  font-weight: 690;
  letter-spacing: -0.035em;
}

p {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
}

.metric-card--amber .metric-card__icon {
  color: #a76f30;
  background: #fbf1e4;
}

.metric-card--blue .metric-card__icon {
  color: #426e8d;
  background: #edf4f8;
}

.metric-card--red .metric-card__icon {
  color: #a84c47;
  background: #faeceb;
}
</style>
