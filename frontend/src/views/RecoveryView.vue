<template>
  <section class="page" data-module="restore-recovery">
    <header class="page-head">
      <div>
        <h2>工序恢复凭据</h2>
        <p class="page-desc">
          修复实施中断重开后继续补齐前后影像：前图馆外实测签收长期有效，后图按来源逐笔收件核对；
          续验只发唯一生效收件凭据，同一笔工序完成申请只登记一次有效完工。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          重开工序恢复
        </button>
        <button class="btn" type="button" @click="reload">刷新凭据</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>

    <div class="recovery-layout">
      <!-- 左侧：恢复中工序列表 -->
      <aside class="recovery-list">
        <h3>恢复中的工序（{{ items.length }}）</h3>
        <button
          v-for="item in items"
          :key="item.entry_id"
          type="button"
          class="recovery-item"
          :class="{ active: selectedId === item.entry_id }"
          :data-testid="`recovery-item-${item.entry_id}`"
          @click="select(item.entry_id)"
        >
          <strong>实施记录 #{{ item.entry_id }} · {{ item.application_no }}</strong>
          <span>{{ item.关联方案 }} / {{ item.操作步骤 }}</span>
          <span class="recovery-state">
            <em :class="item.completed ? 'state-done' : 'state-progress'">
              {{ item.completed ? '已完工' : '恢复中' }}
            </em>
            后图 {{ item.back_candidates.length }} 份
          </span>
        </button>
        <p v-if="!items.length" class="empty-state">暂无中断恢复中的工序</p>
      </aside>

      <!-- 右侧：凭据核对与办理 -->
      <div v-if="snapshot" class="recovery-detail" data-testid="recovery-detail">
        <div class="detail-head">
          <h3>实施记录 #{{ snapshot.entry_id }}（{{ snapshot.application_no }}）</h3>
          <span class="tag">{{ snapshot.process_status }}</span>
        </div>

        <!-- 前图与馆外实测 -->
        <article class="credential-card front-card">
          <h4>前图与馆外实测凭据</h4>
          <template v-if="snapshot.front">
            <dl class="credential-grid">
              <div><dt>影像出处</dt><dd>{{ snapshot.front.image_ref }}</dd></div>
              <div><dt>采集时间</dt><dd>{{ snapshot.front.captured_at }}</dd></div>
              <div><dt>批次</dt><dd>{{ snapshot.front.batch || '—' }}</dd></div>
              <div><dt>收件时间</dt><dd>{{ snapshot.front.received_at }}</dd></div>
            </dl>
            <div v-if="snapshot.front.measurement" class="measurement">
              <p>
                <strong>实测签收 {{ snapshot.front.measurement_receipt_no }}</strong>
                （{{ snapshot.front.measurement_signed_at }}）
              </p>
              <p>复核员：{{ snapshot.front.measurement.measured_by }}</p>
              <p>读数：{{ snapshot.front.measurement.readings }}</p>
              <p class="muted">馆外已签收的真实测量续验持续有效，按原案可回查。</p>
            </div>
            <p v-else class="warning-text">前图已收件，馆外实测尚未签收。</p>
          </template>
          <div v-else class="inline-form">
            <p class="muted">登记第一次上传时已收件的前图并由馆外复核员实测签收。</p>
            <input v-model="frontForm.image" placeholder="前图影像引用（如 BEFORE-001.dng）" data-testid="front-image" />
            <input v-model="frontForm.capturedAt" placeholder="采集时间（YYYY-MM-DDTHH:mm:ss）" data-testid="front-captured" />
            <input v-model="frontForm.batch" placeholder="影像批次（可空）" />
            <input v-model="frontForm.measurer" placeholder="馆外复核员" data-testid="front-measurer" />
            <input v-model="frontForm.readings" placeholder="实测读数" data-testid="front-readings" />
            <button class="btn primary" type="button" :disabled="busy" @click="submitOpen">建立恢复凭据并签收实测</button>
          </div>
        </article>

        <!-- 后图候选 -->
        <article class="credential-card">
          <h4>后图收件凭据（同工序多来源，逐笔核对）</h4>
          <table class="data-table back-table">
            <thead>
              <tr>
                <th>收件凭据</th><th>来源/批次</th><th>影像与采集时间</th><th>传输</th><th>复核结论</th><th>效力</th><th>办理</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="candidate in snapshot.back_candidates" :key="candidate.receipt_no"
                  :data-testid="`back-row-${candidate.receipt_no}`">
                <td>{{ candidate.receipt_no }}</td>
                <td>{{ candidate.source }}<br /><small class="muted">{{ candidate.batch || '无批次' }}</small></td>
                <td>{{ candidate.image_ref }}<br /><small class="muted">采集 {{ candidate.captured_at }}</small></td>
                <td>
                  {{ candidate.delivery_state }}
                  <small v-if="candidate.received_at" class="muted"><br />收件 {{ candidate.received_at }}</small>
                </td>
                <td>{{ candidate.review_state }}</td>
                <td>
                  <em v-if="candidate.effective" class="state-done">唯一生效</em>
                  <em v-else-if="snapshot.completed" class="muted">留存核对</em>
                  <span v-else class="muted">待续验</span>
                </td>
                <td class="row-actions">
                  <button v-if="candidate.delivery_state === '传输中'" class="link" type="button"
                          :data-testid="`retry-${candidate.receipt_no}`"
                          @click="onRetry(candidate.receipt_no)">重试原读数请求</button>
                  <template v-if="candidate.delivery_state === '已收件' && candidate.review_state === '待复核'">
                    <button class="link" type="button"
                            :data-testid="`qualify-${candidate.receipt_no}`"
                            @click="onReview(candidate.receipt_no, true)">确认满足取证</button>
                    <button class="link danger" type="button"
                            @click="onReview(candidate.receipt_no, false)">不满足</button>
                  </template>
                </td>
              </tr>
            </tbody>
          </table>

          <div v-if="!snapshot.completed" class="inline-form">
            <p class="muted">补传后图：复核员只确认取证是否合格，不指定采用哪张；续验按「原时候相机文件优先」确定唯一出处。</p>
            <div class="form-row">
              <select v-model="backForm.source" data-testid="back-source">
                <option value="原时候相机文件">原时候相机文件（续传）</option>
                <option value="现场重拍">现场重拍（同工序重新拍摄）</option>
              </select>
              <input v-model="backForm.image" placeholder="后图影像引用" data-testid="back-image" />
              <input v-model="backForm.capturedAt" placeholder="采集时间" data-testid="back-captured" />
              <input v-model="backForm.batch" placeholder="影像批次（可空）" />
              <select v-model="backForm.deliveryState" data-testid="back-delivery">
                <option value="已收件">已收件</option>
                <option value="传输中">传输中（后图断开）</option>
              </select>
              <button class="btn primary" type="button" :disabled="busy" data-testid="back-intake-btn"
                      @click="onIntake">登记收件凭据</button>
            </div>
          </div>
        </article>

        <!-- 续验与完工 -->
        <article class="credential-card">
          <h4>续验与完工凭据</h4>
          <div v-if="snapshot.completion" class="completion-box">
            <p>
              <strong class="state-done">{{ snapshot.completion.receipt_no }}</strong>
              为该工序唯一生效完工凭据（申请号 {{ snapshot.completion.application_no }}，
              登记于 {{ snapshot.completion.registered_at }}）
            </p>
            <dl class="credential-grid">
              <div><dt>采纳后图凭据</dt><dd>{{ snapshot.adopted_back_receipt_no }}</dd></div>
              <div><dt>实际采用出处</dt><dd>{{ completionEvidence('back_source') }}</dd></div>
              <div><dt>采纳影像</dt><dd>{{ completionEvidence('back_image') }}</dd></div>
              <div><dt>前图实测凭据</dt><dd>{{ completionEvidence('front_measurement_receipt_no') }}</dd></div>
            </dl>
            <details>
              <summary>未采纳影像（保留收件记录，仅作核对）</summary>
              <ul class="archived-list">
                <li v-for="archived in archivedNotAdopted" :key="archived.receipt_no">
                  {{ archived.receipt_no }} · {{ archived.source }} · {{ archived.image_ref }}
                  （采集 {{ archived.captured_at }}）— {{ archived.reason }}
                </li>
                <li v-if="!archivedNotAdopted.length" class="muted">无</li>
              </ul>
            </details>
          </div>
          <template v-else>
            <p class="muted">继续原验收申请：系统核对仍可办理的收件方向，向当前可采用的后图发唯一生效收件凭据。</p>
            <button class="btn primary" type="button" :disabled="busy" data-testid="continue-acceptance"
                    @click="onContinue">继续原验收申请（续验）</button>
          </template>
        </article>

        <!-- 事件链 -->
        <article class="credential-card">
          <h4>凭据事件链（按原案回查）</h4>
          <ol class="event-list">
            <li v-for="event in snapshot.events" :key="event.seq">
              <span class="event-time">{{ event.at }}</span>
              <strong>{{ event.action }}</strong>
              <span class="muted">{{ event.detail }}</span>
            </li>
          </ol>
        </article>
      </div>
      <div v-else class="recovery-detail empty-state">请选择左侧恢复中的工序查看凭据</div>
    </div>

    <!-- 重开新工序 -->
    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal" @click.self="showCreate = false">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>重开工序恢复</h3>
        <label class="create-field"><span>实施记录 ID</span>
          <input v-model.number="createForm.entryId" type="number" required data-testid="create-entry-id" />
        </label>
        <label class="create-field"><span>前图影像引用</span>
          <input v-model="createForm.frontImage" required data-testid="create-front-image" />
        </label>
        <label class="create-field"><span>前图采集时间</span>
          <input v-model="createForm.capturedAt" required placeholder="YYYY-MM-DDTHH:mm:ss" />
        </label>
        <label class="create-field"><span>影像批次（可空）</span><input v-model="createForm.batch" /></label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" type="submit" :disabled="busy">建立恢复凭据</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  continueAcceptance,
  getRecovery,
  intakeBack,
  listRecoveries,
  openRecovery,
  reviewBack,
  retryBack,
  signFrontMeasurement,
  type RecoverySnapshot,
} from '@/api/recovery-service'

const items = ref<RecoverySnapshot[]>([])
const selectedId = ref<number | null>(null)
const snapshot = ref<RecoverySnapshot | null>(null)
const errorMessage = ref('')
const busy = ref(false)
const showCreate = ref(false)

const frontForm = reactive({ image: '', capturedAt: '', batch: '', measurer: '', readings: '' })
const backForm = reactive({
  source: '原时候相机文件',
  image: '',
  capturedAt: '',
  batch: '',
  deliveryState: '已收件',
})
const createForm = reactive({ entryId: null as number | null, frontImage: '', capturedAt: '', batch: '' })

function fail(message: string) {
  errorMessage.value = message
}

async function reload() {
  errorMessage.value = ''
  try {
    items.value = await listRecoveries()
    if (selectedId.value === null && items.value.length) {
      await select(items.value[0].entry_id)
    } else if (selectedId.value !== null) {
      await select(selectedId.value)
    }
  } catch (error) {
    fail(error instanceof Error ? error.message : '恢复凭据读取失败')
  }
}

async function select(entryId: number) {
  selectedId.value = entryId
  try {
    snapshot.value = await getRecovery(entryId)
  } catch (error) {
    fail(error instanceof Error ? error.message : '凭据详情读取失败')
  }
}

function openCreate() {
  createForm.entryId = null
  createForm.frontImage = ''
  createForm.capturedAt = ''
  createForm.batch = ''
  showCreate.value = true
}

async function submitCreate() {
  if (createForm.entryId === null) {
    fail('请填写实施记录 ID')
    return
  }
  busy.value = true
  try {
    const result = await openRecovery(createForm.entryId, {
      front_image: createForm.frontImage,
      captured_at: createForm.capturedAt,
      batch: createForm.batch,
    })
    if (!result.ok) {
      fail(result.message)
      return
    }
    showCreate.value = false
    await reload()
    await select(createForm.entryId)
  } finally {
    busy.value = false
  }
}

async function submitOpen() {
  if (!snapshot.value || !frontForm.image || !frontForm.capturedAt) {
    fail('前图影像引用与采集时间为必填')
    return
  }
  busy.value = true
  try {
    const entryId = snapshot.value.entry_id
    let result = await openRecovery(entryId, {
      front_image: frontForm.image,
      captured_at: frontForm.capturedAt,
      batch: frontForm.batch,
    })
    if (!result.ok) {
      fail(result.message)
      return
    }
    if (frontForm.measurer && frontForm.readings) {
      const measured = await signFrontMeasurement(entryId, {
        measured_by: frontForm.measurer,
        readings: frontForm.readings,
      })
      if (!measured.ok) {
        fail(measured.message)
        return
      }
    }
    await select(entryId)
  } finally {
    busy.value = false
  }
}

async function onIntake() {
  if (!snapshot.value || !backForm.image || !backForm.capturedAt) {
    fail('后图影像引用与采集时间为必填')
    return
  }
  busy.value = true
  try {
    const result = await intakeBack(snapshot.value.entry_id, {
      source: backForm.source,
      image_ref: backForm.image,
      captured_at: backForm.capturedAt,
      batch: backForm.batch,
      delivery_state: backForm.deliveryState,
    })
    if (!result.ok) {
      fail(result.message)
      return
    }
    backForm.image = ''
    backForm.capturedAt = ''
    backForm.batch = ''
    await select(snapshot.value.entry_id)
  } finally {
    busy.value = false
  }
}

async function onRetry(receiptNo: string) {
  if (!snapshot.value) return
  busy.value = true
  try {
    const result = await retryBack(snapshot.value.entry_id, receiptNo)
    if (!result.ok) fail(result.message)
    else await select(snapshot.value.entry_id)
  } finally {
    busy.value = false
  }
}

async function onReview(receiptNo: string, eligible: boolean) {
  if (!snapshot.value) return
  busy.value = true
  try {
    const result = await reviewBack(snapshot.value.entry_id, receiptNo, eligible)
    if (!result.ok) fail(result.message)
    else await select(snapshot.value.entry_id)
  } finally {
    busy.value = false
  }
}

async function onContinue() {
  if (!snapshot.value) return
  busy.value = true
  try {
    const result = await continueAcceptance(snapshot.value.entry_id)
    if (!result.ok) {
      fail(result.message)
      return
    }
    errorMessage.value = result.message
    await select(snapshot.value.entry_id)
  } finally {
    busy.value = false
  }
}

function completionEvidence(key: string): string {
  const evidence = snapshot.value?.completion?.evidence as Record<string, string> | undefined
  return evidence?.[key] ?? '—'
}

type ArchivedEvidence = {
  receipt_no: string
  source: string
  image_ref: string
  captured_at: string
  reason: string
}

const archivedNotAdopted = computed<ArchivedEvidence[]>(() => {
  const evidence = snapshot.value?.completion?.evidence as
    | { archived_not_adopted?: ArchivedEvidence[] }
    | undefined
  return evidence?.archived_not_adopted ?? []
})

onMounted(reload)
</script>

<style scoped>
.recovery-layout {
  display: grid;
  grid-template-columns: 320px 1fr;
  gap: 20px;
  align-items: start;
}
@media (max-width: 980px) {
  .recovery-layout { grid-template-columns: 1fr; }
}
.recovery-list {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px;
}
.recovery-list h3 { margin: 0 0 10px; font-size: 15px; }
.recovery-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
  text-align: left;
  background: #f8fafc;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px;
  margin-bottom: 8px;
  cursor: pointer;
}
.recovery-item.active { border-color: #2563eb; background: #eff6ff; }
.recovery-state { font-size: 12px; color: var(--muted); }
.state-done { color: #16a34a; font-style: normal; font-weight: 600; }
.state-progress { color: #d97706; font-style: normal; font-weight: 600; }
.recovery-detail { display: flex; flex-direction: column; gap: 16px; }
.detail-head { display: flex; align-items: center; gap: 10px; }
.credential-card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
}
.credential-card h4 { margin: 0 0 12px; font-size: 15px; }
.front-card { border-left: 4px solid #2563eb; }
.credential-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 10px;
  margin: 0 0 10px;
}
.credential-grid dt { font-size: 12px; color: var(--muted); }
.credential-grid dd { margin: 2px 0 0; }
.measurement { background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 8px; padding: 10px 12px; }
.measurement p { margin: 4px 0; }
.muted { color: var(--muted); }
.warning-text { color: #d97706; }
.back-table { font-size: 13px; }
.inline-form { display: flex; flex-direction: column; gap: 8px; margin-top: 12px; }
.form-row { display: flex; flex-wrap: wrap; gap: 8px; }
.form-row input, .form-row select { flex: 1 1 160px; }
.inline-form input, .inline-form select {
  padding: 8px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
}
.completion-box { background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 8px; padding: 12px; }
.archived-list { margin: 8px 0 0; padding-left: 18px; font-size: 13px; }
.event-list { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 8px; }
.event-time { color: var(--muted); font-size: 12px; margin-right: 8px; }
.row-actions .danger { color: #dc2626; }
</style>
