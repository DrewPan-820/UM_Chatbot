<template>
  <div class="auth-wrap">
    <div class="auth-card">
      <h2>登录 / 注册</h2>
      <p class="subtitle">登录后根据角色进入 Admin 或 User 视图</p>

      <el-tabs v-model="activeTab" stretch>
        <el-tab-pane label="登录" name="login">
          <el-form :model="loginForm" label-position="top">
            <el-form-item label="用户名">
              <el-input v-model="loginForm.username" placeholder="请输入用户名" />
            </el-form-item>
            <el-form-item label="密码">
              <el-input
                v-model="loginForm.password"
                type="password"
                show-password
                placeholder="请输入密码"
                @keyup.enter="handleLogin"
              />
            </el-form-item>
            <el-button type="primary" :loading="submitting" @click="handleLogin" style="width: 100%">
              登录
            </el-button>
          </el-form>
        </el-tab-pane>

        <el-tab-pane label="注册" name="register">
          <el-form :model="registerForm" label-position="top">
            <el-form-item label="用户名">
              <el-input v-model="registerForm.username" placeholder="请输入用户名" />
            </el-form-item>
            <el-form-item label="密码">
              <el-input
                v-model="registerForm.password"
                type="password"
                show-password
                placeholder="请输入密码"
                @keyup.enter="handleRegister"
              />
            </el-form-item>
            <el-form-item label="角色">
              <el-radio-group v-model="registerForm.role">
                <el-radio-button label="user">User</el-radio-button>
                <el-radio-button label="admin">Admin</el-radio-button>
              </el-radio-group>
            </el-form-item>
            <el-form-item v-if="registerForm.role === 'admin'" label="管理员邀请码">
              <el-input
                v-model="registerForm.adminInviteCode"
                placeholder="请输入管理员邀请码"
              />
            </el-form-item>
            <el-button type="primary" :loading="submitting" @click="handleRegister" style="width: 100%">
              注册并登录
            </el-button>
          </el-form>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { login, register } from '../api/index.js'

const emit = defineEmits(['authenticated'])

const activeTab = ref('login')
const submitting = ref(false)

const loginForm = ref({
  username: '',
  password: '',
})

const registerForm = ref({
  username: '',
  password: '',
  role: 'user',
  adminInviteCode: '',
})

async function handleLogin() {
  if (!loginForm.value.username || !loginForm.value.password) {
    ElMessage.warning('请填写用户名和密码')
    return
  }
  submitting.value = true
  try {
    const data = await login(loginForm.value.username, loginForm.value.password)
    emit('authenticated', data)
    ElMessage.success('登录成功')
  } catch (err) {
    ElMessage.error(err?.response?.data?.error || '登录失败')
  } finally {
    submitting.value = false
  }
}

async function handleRegister() {
  if (!registerForm.value.username || !registerForm.value.password) {
    ElMessage.warning('请填写用户名和密码')
    return
  }
  submitting.value = true
  try {
    const data = await register(
      registerForm.value.username,
      registerForm.value.password,
      registerForm.value.role,
      registerForm.value.adminInviteCode,
    )
    emit('authenticated', data)
    ElMessage.success('注册成功')
  } catch (err) {
    ElMessage.error(err?.response?.data?.error || '注册失败')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.auth-wrap {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--bg-primary);
  padding: 20px;
}

.auth-card {
  width: 420px;
  background: var(--bg-secondary);
  border: 1px solid var(--border-color);
  border-radius: 12px;
  padding: 22px;
}

.subtitle {
  margin: 4px 0 14px;
  color: var(--text-secondary);
  font-size: 13px;
}
</style>
