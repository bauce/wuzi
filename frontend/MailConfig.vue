<script setup lang="ts">
import { onMounted, ref } from "vue";
import { ElMessage } from "element-plus";
import { Message, Refresh } from "@element-plus/icons-vue";

type Row = Record<string, any>;

const props = defineProps<{
  api: (path: string, body?: Row) => Promise<any>;
}>();

const busy = ref(false);
const loading = ref(false);
const testEmail = ref("");
const form = ref<Row>({
  enabled: false,
  smtp_host: "smtp.qq.com",
  smtp_port: 465,
  use_ssl: true,
  sender_name: "JQ 物资管理系统",
  sender_email: "",
  auth_code: "",
  has_auth_code: false,
  updated_at: null,
});

async function loadConfig() {
  loading.value = true;
  try {
    const res = await props.api("manage/mail");
    form.value = { ...res, auth_code: "" };
    if (!testEmail.value && res.sender_email) testEmail.value = res.sender_email;
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    loading.value = false;
  }
}

function applyQQPreset() {
  form.value.smtp_host = "smtp.qq.com";
  form.value.smtp_port = 465;
  form.value.use_ssl = true;
  ElMessage.success("已填入 QQ 邮箱 SMTP 默认参数");
}

async function save() {
  if (busy.value) return;
  busy.value = true;
  try {
    const res = await props.api("manage/mail", {
      enabled: !!form.value.enabled,
      smtp_host: String(form.value.smtp_host || "").trim(),
      smtp_port: Number(form.value.smtp_port || 465),
      use_ssl: !!form.value.use_ssl,
      sender_name: String(form.value.sender_name || "").trim(),
      sender_email: String(form.value.sender_email || "").trim(),
      auth_code: String(form.value.auth_code || "").trim(),
    });
    form.value.has_auth_code = res.has_auth_code;
    form.value.auth_code = "";
    ElMessage.success("送货邮箱配置已保存");
    await loadConfig();
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function sendTest() {
  if (busy.value) return;
  if (!testEmail.value.trim()) {
    ElMessage.error("请输入测试收件邮箱");
    return;
  }
  busy.value = true;
  try {
    const res = await props.api("manage/mail/test", {
      to_email: testEmail.value.trim(),
    });
    ElMessage.success(res.message || "测试邮件发送成功");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

onMounted(loadConfig);
</script>

<template>
  <div class="bar">
    <h1>送货邮箱配置</h1>
    <button type="button" class="gen-btn" :disabled="loading" @click="loadConfig">
      <Refresh />刷新配置
    </button>
  </div>

  <div class="mail-layout">
    <section class="panel mail-panel">
      <div class="mail-head">
        <div>
          <b>SMTP 发件服务设置</b>
          <p>用于向供应商和库管人员的 QQ 邮箱自动发送送货、退回、签字与入库通知。</p>
        </div>
        <button type="button" class="gen-btn" @click="applyQQPreset">
          <Message />QQ 邮箱预设
        </button>
      </div>

      <form class="mail-form" @submit.prevent="save">
        <label class="switch-line">
          <input type="checkbox" v-model="form.enabled" />
          <span>启用自动邮件推送（送货提交、退回更正、待签字、双方签完入库时触发）</span>
        </label>

        <div class="pair">
          <label>
            SMTP 服务器
            <input
              v-model="form.smtp_host"
              required
              maxlength="120"
              placeholder="smtp.qq.com"
              autocorrect="off"
              autocapitalize="none"
              spellcheck="false"
            />
          </label>
          <label>
            端口
            <input
              v-model.number="form.smtp_port"
              required
              type="number"
              min="1"
              max="65535"
              placeholder="465"
            />
          </label>
        </div>

        <label class="switch-line">
          <input type="checkbox" v-model="form.use_ssl" />
          <span>使用 SSL/TLS 加密连接（QQ 邮箱 465 端口推荐开启）</span>
        </label>

        <div class="pair">
          <label>
            发件人显示名称
            <input
              v-model="form.sender_name"
              maxlength="80"
              placeholder="JQ 物资管理系统"
            />
          </label>
          <label>
            发件人邮箱账号
            <input
              v-model="form.sender_email"
              type="email"
              maxlength="120"
              placeholder="例如：12345678@qq.com"
              autocorrect="off"
              autocapitalize="none"
              spellcheck="false"
            />
          </label>
        </div>

        <label>
          SMTP 授权码（非 QQ 登录密码）
          <input
            v-model="form.auth_code"
            type="password"
            maxlength="256"
            autocomplete="new-password"
            :placeholder="
              form.has_auth_code
                ? '已保存授权码（留空保持不变，输入则覆盖）'
                : '请输入 16 位邮箱 SMTP 授权码'
            "
          />
        </label>

        <div class="end">
          <span v-if="form.updated_at" class="upd">
            上次更新：{{ form.updated_at.replace("T", " ") }}
          </span>
          <button type="submit" class="primary" :disabled="busy">保存配置</button>
        </div>
      </form>
    </section>

    <div class="mail-side">
      <section class="panel mail-panel">
        <b>发送测试邮件</b>
        <p>请先点击左侧「保存配置」，再输入一个收件 QQ 邮箱验证连通性。</p>
        <div class="input-with-btn">
          <input
            v-model="testEmail"
            type="email"
            placeholder="输入接收测试的 QQ 邮箱"
            autocorrect="off"
            autocapitalize="none"
            spellcheck="false"
          />
          <button type="button" class="primary" :disabled="busy" @click="sendTest">
            发送测试
          </button>
        </div>
      </section>

      <section class="panel mail-panel guide">
        <b>QQ 邮箱 + 微信推送配置指引</b>
        <ol>
          <li>登录网页版 <b>QQ 邮箱 → 设置 → 账号</b>，开启「POP3/IMAP/SMTP/Exchange/CardDAV/CalDAV 服务」。</li>
          <li>点击「生成授权码」，把得到的 16 位授权码填入左侧「SMTP 授权码」。</li>
          <li>在人员管理中为相关供应商、库管员填写对应的 <b>QQ 邮箱</b>。</li>
          <li>接收人在微信中关注并启用官方「<b>QQ邮箱提醒</b>」公众号，即可实现微信实时弹窗提醒。</li>
        </ol>
      </section>
    </div>
  </div>
</template>

<style scoped>
.mail-layout {
  display: grid;
  grid-template-columns: 1.4fr 1fr;
  gap: 18px;
  margin-top: 20px;
  align-items: start;
}
.mail-panel {
  margin-top: 0;
  padding: 20px 22px;
}
.mail-side {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.mail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}
.mail-head b,
.mail-side b {
  font-size: 16px;
  color: #133b39;
}
.mail-head p,
.mail-side p {
  margin: 4px 0 12px;
  font-size: 13px;
}
.switch-line {
  display: flex !important;
  align-items: center;
  gap: 8px;
  background: #f5faf9;
  border: 1px solid #dfece9;
  padding: 10px 12px;
  border-radius: 9px;
  margin: 12px 0;
  cursor: pointer;
}
.upd {
  margin-right: auto;
  font-size: 12px;
  color: #5b7876;
}
.guide ol {
  margin: 10px 0 0;
  padding-left: 18px;
  color: #466564;
  display: grid;
  gap: 8px;
  font-size: 13px;
}
@media (max-width: 900px) {
  .mail-layout {
    grid-template-columns: 1fr;
  }
}
</style>
