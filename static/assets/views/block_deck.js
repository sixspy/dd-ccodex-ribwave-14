window.BlockDeck = {
  props: {
    form: { type: Object, required: true },
    preview: { type: Object, default: null },
    busy: { type: Boolean, default: false },
    heading: { type: String, default: "分组预览" },
    showPush: { type: Boolean, default: true },
    showDecode: { type: Boolean, default: true },
    showBlocks: { type: Boolean, default: true },
  },
  emits: ["decode", "push"],
  computed: {
    blocks() {
      return (this.preview && this.preview.blocks) || [];
    },
    afText() {
      const rows = (this.preview && this.preview.af) || [];
      if (!rows.length) return "这组没有交替频率";
      return rows.map((item) => item.label).join("  ");
    },
  },
  methods: {
    bitHint(block) {
      if (!block || block.ok) return "校验对齐";
      if (block.clash) return "偏移落到另一组型";
      if (block.error_bit === null || block.error_bit === undefined) return "校验对不上";
      return "高位起第 " + (block.error_bit + 1) + " 位";
    },
    lampClass() {
      if (!this.preview) return "lamp-off";
      if (this.preview.power_frame) {
        return this.preview.power_frame.over ? "lamp-red" : "lamp-amber";
      }
      return this.preview.airable ? "lamp-green" : "lamp-red";
    },
    lampText() {
      if (!this.preview) return "未判";
      if (this.preview.power_frame) {
        if (this.preview.power_frame.over) return "禁播·硬熔断";
        if (this.preview.power_frame.blocked) return "粘滞禁播";
        return "功率计量·不可播";
      }
      return this.preview.airable ? "可播" : "禁播";
    },
  },
  template: `
    <section class="deck">
      <header class="deck-head">
        <p class="eyebrow">RDS</p>
        <h2>{{ heading }}</h2>
        <div v-if="preview" class="air-lamp" :class="lampClass()">
          <i></i><span>{{ lampText() }}</span>
        </div>
      </header>
      <div class="composer">
        <label>带号</label>
        <input v-model="form.reel_no" maxlength="40" />
        <label>分组十六进制</label>
        <textarea v-model="form.hex_body" spellcheck="false" placeholder="四块信息字，或带校验字的 28 位，或 FE 起始的 UECP 帧"></textarea>
        <label>备注</label>
        <input v-model="form.note" maxlength="200" />
        <div class="row">
          <button v-if="showDecode" class="ghost" type="button" :disabled="busy" @click="$emit('decode')">先预览</button>
          <button v-if="showPush" class="primary" type="button" :disabled="busy" @click="$emit('push')">送入播出</button>
        </div>
      </div>
      <div class="summary" v-if="preview">
        <div v-if="preview.power_frame" class="power-frame" :class="{ hot: preview.power_frame.over }">
          <b>UECP 功率控制帧 · {{ preview.power_frame.site_name || preview.power_frame.site_code }}</b>
          <span class="sub">
            台址 {{ preview.power_frame.site_code || '----' }} · 幅值 {{ preview.power_frame.power_w }} 瓦
            <template v-if="preview.power_frame.licensed_w"> / 执照 {{ preview.power_frame.licensed_w }} 瓦</template>
          </span>
          <span v-if="preview.power_frame.over" class="cutoff">
            幅值冲破执照：入口硬熔断，本帧丢弃、不进缓冲草稿，正式播出册不净增，该台址即刻粘滞禁播
          </span>
          <span v-else-if="preview.power_frame.blocked" class="cutoff warn">台址仍在粘滞禁播，需降幅合规功率帧核准解除</span>
          <span v-else class="sub">合规计量帧：只落功率针，功率帧本身不进正式播出册</span>
        </div>
        <div v-else>
          <b>{{ preview.group_code || '未解出' }}</b>
          <span v-if="preview.pi_hex"> · {{ preview.pi_hex }} {{ preview.call_name }}</span>
          <span v-if="preview.pty_name"> · {{ preview.pty_name }}</span>
        </div>
        <div class="sub" v-if="!preview.power_frame">
          {{ preview.crc_label || '还没有校验' }}
          <span v-if="preview.ps_pair"> · 节目名段 {{ preview.ps_pair }}</span>
          <span v-if="preview.clock && preview.clock.iso"> · {{ preview.clock.iso }}</span>
          <span v-if="preview.radiotext && preview.radiotext.text"> · 文本 {{ preview.radiotext.text }}</span>
        </div>
        <div class="sub" v-if="!preview.power_frame">{{ afText }}</div>
        <ul class="reasons" v-if="preview.reasons && preview.reasons.length">
          <li v-for="(reason, index) in preview.reasons" :key="index">{{ reason.text }}</li>
        </ul>
      </div>
      <div class="blocks" v-if="showBlocks && !(preview && preview.power_frame)">
        <article v-for="block in blocks" :key="block.name" class="block" :class="block.ok ? 'ok' : 'bad'">
          <div class="name">块 {{ block.name }}</div>
          <div class="hex">{{ block.info_hex }}</div>
          <div class="tiny">校验 {{ block.check_hex }}</div>
          <div class="tiny">综合征 {{ block.syndrome_hex }} / 预期 {{ block.expected_hex }}</div>
          <div class="tiny">{{ bitHint(block) }}</div>
        </article>
      </div>
    </section>
  `,
};
