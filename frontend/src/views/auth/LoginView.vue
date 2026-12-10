<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { FormInstance, FormRules } from 'element-plus'
import { ArrowRight, Collection, Lock, User } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()
const formRef = ref<FormInstance>()
const loading = ref(false)
const form = reactive({
  username: '',
  password: '',
})
const rules: FormRules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}

// 仅展示演示账号用户名，口令不写入前端。
// 口令由后端 seed 脚本按 SEED_ADMIN_PASSWORD / SEED_DEMO_PASSWORD 环境变量设置。
const demoAccounts = [
  { role: '系统管理员', username: 'admin', desc: '全部基地' },
  { role: '质量放行员', username: 'qc', desc: '签证放行' },
  { role: '生产统计员', username: 'operator', desc: '农事登记' },
  { role: '数据管理员', username: 'data_steward', desc: '检测归档' },
] as const

const activeDemo = ref<string | null>(null)

function applyDemo(account: (typeof demoAccounts)[number]) {
  form.username = account.username
  form.password = ''
  activeDemo.value = account.username
  formRef.value?.clearValidate()
}

async function submit() {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return
  loading.value = true
  try {
    await auth.login(form.username.trim(), form.password)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/dashboard'
    router.replace(redirect)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <main class="login-page">
    <section class="login-story">
      <div class="story-brand">
        <span class="story-brand__mark"><Collection /></span>
        <span>
          <b>基地采收放行系统</b>
          <small>质量安全管理</small>
        </span>
      </div>

      <div class="story-copy">
        <div class="story-label">QUALITY · EVIDENCE · RESPONSIBILITY</div>
        <h1>让每一次采收放行<br />都有据可查。</h1>
        <p>
          从种植茬口、用药记录到批次核查与合格证，
          把质量安全证据沉淀为清晰、可审计的业务链路。
        </p>
        <div class="story-points">
          <span><i /> 安全间隔期由确定性规则计算</span>
          <span><i /> 知识回答附带真实资料出处</span>
          <span><i /> 人工放行全过程留痕</span>
        </div>
      </div>

      <div class="story-foot">基地质量安全部 · 内部工作系统</div>
    </section>

    <section class="login-panel">
      <div class="login-box">
        <div class="login-heading">
          <div class="eyebrow">WELCOME BACK</div>
          <h2>登录工作台</h2>
          <p>继续处理今日的采收核查与放行任务。</p>
        </div>
        <el-form ref="formRef" :model="form" :rules="rules" label-position="top" @submit.prevent="submit">
          <el-form-item label="用户名" prop="username">
            <el-input v-model="form.username" size="large" placeholder="请输入账号" :prefix-icon="User" />
          </el-form-item>
          <el-form-item label="密码" prop="password">
            <el-input
              v-model="form.password"
              size="large"
              type="password"
              show-password
              placeholder="请输入密码"
              :prefix-icon="Lock"
              @keyup.enter="submit"
            />
          </el-form-item>
          <div class="demo-login">
            <div class="demo-login__hint">演示账号 · 点击填入用户名，口令请向管理员索取</div>
            <div class="demo-login__grid">
              <button
                v-for="account in demoAccounts"
                :key="account.username"
                type="button"
                class="demo-chip"
                :class="{ 'demo-chip--active': activeDemo === account.username }"
                @click="applyDemo(account)"
              >
                <span class="demo-chip__role">{{ account.role }}</span>
                <span class="demo-chip__name">{{ account.username }}</span>
              </button>
            </div>
          </div>
          <el-button class="login-button" type="primary" size="large" :loading="loading" @click="submit">
            进入系统
            <el-icon><ArrowRight /></el-icon>
          </el-button>
        </el-form>
        <p class="security-note">登录行为将记录在系统审计日志中。</p>
      </div>
    </section>
  </main>
</template>

<style scoped>
.login-page {
  display: grid;
  min-height: 100vh;
  grid-template-columns: minmax(0, 1.1fr) minmax(420px, 0.9fr);
  background: #f7f8f5;
}

.login-story {
  position: relative;
  display: flex;
  overflow: hidden;
  flex-direction: column;
  justify-content: space-between;
  padding: 44px clamp(38px, 6vw, 84px);
  color: #f5faf7;
  background:
    radial-gradient(circle at 22% 18%, rgba(109, 158, 133, 0.3), transparent 34%),
    radial-gradient(circle at 83% 78%, rgba(204, 151, 93, 0.16), transparent 32%),
    #173d32;
}

.login-story::after {
  position: absolute;
  right: -18%;
  bottom: -30%;
  width: 70%;
  aspect-ratio: 1;
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 50%;
  box-shadow:
    0 0 0 70px rgba(255, 255, 255, 0.025),
    0 0 0 140px rgba(255, 255, 255, 0.018);
  content: "";
}

.story-brand {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: 12px;
}

.story-brand__mark {
  display: grid;
  width: 40px;
  height: 40px;
  place-items: center;
  border: 1px solid rgba(255, 255, 255, 0.2);
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.08);
}

.story-brand__mark :deep(svg) {
  width: 20px;
}

.story-brand span:last-child {
  display: flex;
  flex-direction: column;
}

.story-brand b {
  font-size: 18px;
  letter-spacing: 0.04em;
}

.story-brand small {
  margin-top: 3px;
  color: rgba(235, 246, 240, 0.55);
  font-size: 9px;
  letter-spacing: 0.14em;
}

.story-copy {
  position: relative;
  z-index: 1;
  width: min(620px, 100%);
}

.story-label {
  color: #a8cbb9;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.17em;
}

.story-copy h1 {
  margin: 22px 0 22px;
  font-size: clamp(40px, 5vw, 66px);
  font-weight: 630;
  letter-spacing: -0.05em;
  line-height: 1.17;
}

.story-copy p {
  max-width: 520px;
  margin: 0;
  color: rgba(239, 247, 242, 0.68);
  font-size: 15px;
  line-height: 1.9;
}

.story-points {
  display: flex;
  flex-direction: column;
  gap: 13px;
  margin-top: 34px;
}

.story-points span {
  display: flex;
  align-items: center;
  gap: 10px;
  color: rgba(243, 249, 245, 0.82);
  font-size: 13px;
}

.story-points i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #d7a66a;
}

.story-foot {
  position: relative;
  z-index: 1;
  color: rgba(229, 241, 234, 0.42);
  font-size: 11px;
  letter-spacing: 0.06em;
}

.login-panel {
  display: grid;
  padding: 40px;
  place-items: center;
}

.login-box {
  width: min(390px, 100%);
}

.login-heading {
  margin-bottom: 32px;
}

.login-heading h2 {
  margin: 10px 0 8px;
  color: #1b2d25;
  font-size: 30px;
  font-weight: 670;
  letter-spacing: -0.035em;
}

.login-heading p {
  margin: 0;
  color: var(--muted);
  font-size: 13px;
}

.demo-login {
  margin: -4px 0 16px;
}

.demo-login__hint {
  margin-bottom: 8px;
  color: #86918a;
  font-size: 11px;
  letter-spacing: 0.02em;
}

.demo-login__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.demo-chip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  min-width: 0;
  padding: 9px 11px;
  border: 1px solid #dfe5e0;
  border-radius: 8px;
  background: #fff;
  color: #2c3e35;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s, box-shadow 0.15s;
}

.demo-chip:hover {
  border-color: #4f8b6d;
  background: #f5f9f6;
}

.demo-chip--active {
  border-color: #2f6b52;
  background: #eef6f1;
  box-shadow: 0 0 0 1px rgba(47, 107, 82, 0.35);
}

.demo-chip__role {
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.demo-chip__name {
  overflow: hidden;
  color: #9aa49d;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.demo-chip--active .demo-chip__name {
  color: #2f6b52;
}

.login-button {
  width: 100%;
  height: 46px;
  margin-top: 8px;
}

.security-note {
  margin: 22px 0 0;
  color: #a0a8a3;
  font-size: 11px;
  text-align: center;
}

@media (max-width: 900px) {
  .login-page {
    grid-template-columns: 1fr;
  }

  .login-story {
    min-height: 330px;
    padding: 28px;
  }

  .story-copy h1 {
    margin-block: 16px;
    font-size: 38px;
  }

  .story-points,
  .story-foot {
    display: none;
  }

  .login-panel {
    padding: 36px 24px 56px;
  }
}
</style>
