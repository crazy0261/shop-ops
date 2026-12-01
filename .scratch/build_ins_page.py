from pathlib import Path

src = Path('app/ui-v0.2/collect-ins.html').read_text(encoding='utf-8')

def replace_between(text, start_marker, end_marker, replacement):
    start = text.index(start_marker)
    end = text.index(end_marker, start)
    return text[:start] + replacement + text[end:]

# 1. session badge + actions
text = src.replace(
    '<span class="badge ok" id="insSession"><span class="dot"></span>已连 @aurora.ins</span>',
    '<span class="badge muted" id="insSession"><span class="dot"></span>未连小号</span>')
text = text.replace(
    '<button class="btn primary" onclick="goCollect()">开始采集</button>',
    '<button class="btn primary" id="insStart" onclick="goCollect()" disabled title="未连接采集账号">开始采集</button>')
text = text.replace(
    '<button class="btn ghost sm" onclick="Shell.toast(\'已按本机库重新拉取 148 条素材\',\'ok\')">刷新</button>',
    '<button class="btn ghost sm" onclick="reloadSamples()">刷新</button>')
text = text.replace('onclick="Shell.export(\'ins-material\')"', 'onclick="exportCsv()"')

# 2. stats
STATS = '''  <div class="stat-grid" style="margin-bottom:14px">
    <div class="stat"><div class="stat-k">采集批次</div><div class="stat-v" id="insBatches">—<small>批</small></div><div class="stat-sub">批次接口未提供，先按 0 展示</div></div>
    <div class="stat"><div class="stat-k">有原图</div><div class="stat-v" id="insCovered">—<small>条</small></div><div class="stat-sub" id="insCoveredSub">0 条中 0 条带原图</div></div>
    <div class="stat"><div class="stat-k">可能重复</div><div class="stat-v" id="insDup">—<small>组</small></div><div class="stat-sub">判重命中 + 配额剔除</div></div>
    <div class="stat"><div class="stat-k">仅参考</div><div class="stat-v" id="insRef">—<small>条</small></div><div class="stat-sub">不可直接发布</div></div>
  </div>

'''
text = replace_between(text, '  <div class="stat-grid" style="margin-bottom:14px">', '  <div class="notice info">', STATS)

# 3. tabs counts
text = text.replace('素材<span class="n">148</span>', '素材<span class="n" id="insCountMaterial">—</span>')
text = text.replace('同图<span class="n">9</span>', '同图<span class="n" id="insCountDupe">—</span>')
text = text.replace('批次<span class="n">12</span>', '批次<span class="n">0</span>')

# 4. material views: keep filters/import (50-88), replace views block
MATERIAL = '''    <!-- 素材 -->
    <div class="card-bd" data-pane-group="ins" data-pane="material">
      <div class="row" style="justify-content:space-between;align-items:flex-start">
        <div class="filters">
          <select class="select" style="width:150px" disabled title="批次接口未提供"><option>全部批次</option></select>
          <select class="select" style="width:126px" disabled title="类型字段未提供"><option>全部类型</option></select>
          <select class="select" style="width:126px" disabled title="尺寸字段未提供"><option>全部尺寸</option></select>
        </div>
        <div class="row tight">
          <span class="dim" style="font-size:11.5px">视图</span>
          <button class="chip active" data-view="grid">网格</button>
          <button class="chip" data-view="feed">信息流</button>
          <button class="chip" data-view="list">列表</button>
        </div>
      </div>

      <div class="hr"></div>

      <div class="row" style="gap:8px">
        <span class="label nowrap" style="margin:0">导入单帖</span>
        <input class="input" id="insUrl" style="flex:1;min-width:260px" placeholder="未连接小号，单帖采集不可用" disabled>
        <button class="btn sm" disabled title="合规通道未接入">抓公开图并入库</button>
      </div>
      <div class="hint" style="margin-top:6px">只抓公开帖子；需要先连小号。本版合规通道未接入，采集按钮保持禁用，不伪造数据。</div>

      <div id="view-grid" class="grid g4" style="margin-top:14px;gap:10px"></div>
      <div id="view-feed" style="display:none;margin-top:14px"></div>
      <div id="view-list" style="display:none;margin-top:14px">
        <div class="tbl-wrap">
          <table class="tbl">
            <thead><tr><th>帖子</th><th>作者</th><th class="num">赞 · 评论</th><th>版权</th><th>状态</th><th>采集时间</th></tr></thead>
            <tbody id="insRows"></tbody>
          </table>
        </div>
      </div>
    </div>

'''
text = replace_between(text, '    <!-- 素材 -->', '    <!-- 同图 -->', MATERIAL)

DUPE = '''    <!-- 同图 -->
    <div class="card-bd" data-pane-group="ins" data-pane="dupe" style="display:none">
      <div class="notice info" style="margin-bottom:12px">
        <span class="n-title">同图</span>三重去重同时命中「指纹距离 ≤8 且 时长差 ≤2 秒 且 同作者」才算重复；只命中一两条不算。
      </div>
      <div class="tbl-wrap">
        <table class="tbl">
          <thead><tr><th>帖子</th><th>作者</th><th>指纹</th><th>状态</th><th>采集时间</th></tr></thead>
          <tbody id="insDupeRows"><tr><td colspan="5" class="tbl-empty">暂无判重命中的帖子</td></tr></tbody>
        </table>
      </div>
    </div>

'''
text = replace_between(text, '    <!-- 同图 -->', '    <!-- 批次 -->', DUPE)

BATCH = '''    <!-- 批次 -->
    <div class="card-bd" data-pane-group="ins" data-pane="batch" style="display:none">
      <div class="notice warn" style="margin-bottom:12px">
        <span class="n-title">批次</span>批次列表接口未提供；采集未接入合规通道前，这里只显示空态。
      </div>
      <div class="tbl-wrap">
        <table class="tbl">
          <thead><tr><th>批次</th><th class="num">条数</th><th>状态</th><th>创建时间</th></tr></thead>
          <tbody><tr><td colspan="4" class="tbl-empty">暂无采集批次</td></tr></tbody>
        </table>
      </div>
    </div>

'''
text = replace_between(text, '    <!-- 批次 -->', '    <!-- 采集 -->', BATCH)

COLLECT = '''    <!-- 采集 -->
    <div class="card-bd" data-pane-group="ins" data-pane="collect" style="display:none">
      <div class="filters" style="margin-bottom:12px">
        <button class="chip active" data-mode="tag" onclick="setMode('tag')">按标签找</button>
        <button class="chip" data-mode="account" onclick="setMode('account')">按账号找</button>
        <span class="hint">两种模式的入库结构一致，只是入口不同。</span>
      </div>
      <div class="notice warn">
        <span class="n-title">未连接</span>采集一律走人在场的合规通道；本版未接入小号会话，采集按钮禁用。不要把密码写进页面或日志。
      </div>
      <div class="grid g2" style="align-items:start">
        <div>
          <div class="field">
            <label class="label" id="modeLabel">填标签<span class="req">*</span></label>
            <textarea class="textarea" id="modeInput" placeholder="一行一个，最多 5 个&#10;例如：storagebox / organizers / smallspaces" disabled></textarea>
            <div class="hint">一行一个，最多 5 个；阈值与配额写死在规则里，界面不提供调整。</div>
          </div>
          <div class="grid g2" style="gap:10px">
            <div class="field">
              <label class="label">每个抓多少条</label>
              <input class="input mono" id="perCount" value="50" disabled>
              <div class="hint">默认 50，最多 200。</div>
            </div>
            <div class="field">
              <label class="label">至少多少赞</label>
              <input class="input mono" id="minLike" value="0" disabled>
              <div class="hint">默认 0，含等于。</div>
            </div>
          </div>
          <div class="field">
            <label class="label">给这批起个名</label>
            <input class="input" id="batchName" placeholder="例如：0713 收纳箱美国区" disabled>
            <div class="hint">只在批次列表里显示，不写入帖子。</div>
          </div>
          <div class="row">
            <button class="btn primary" disabled title="未连接采集账号">开始采集</button>
            <span class="hint">未连小号：先点右上角「连小号」查看合规说明。</span>
          </div>
        </div>
        <div>
          <div class="card" style="margin-top:0">
            <div class="card-hd"><div class="card-title">最近批次<span class="sub">用于判断大致产出</span></div></div>
            <div class="card-bd" style="padding:0">
              <table class="tbl">
                <thead><tr><th>批次</th><th class="num">条数</th><th>状态</th></tr></thead>
                <tbody><tr><td colspan="3" class="tbl-empty">暂无批次</td></tr></tbody>
              </table>
            </div>
            <div class="card-ft"><span class="hint">失败原因和重试入口在「批次」页签。</span></div>
          </div>
          <div class="notice" style="margin:12px 0 0">
            <span class="n-title">采集边界</span>只抓公开内容，不抓私密帖、不抓评论作者隐私；收藏和分享数不公开，字段直接留空。
          </div>
        </div>
      </div>
    </div>

'''
text = replace_between(text, '    <!-- 采集 -->', '  </div>\n\n</main>', COLLECT)

# 5. login modal
LOGIN = '''<!-- 登录弹窗 -->
<div class="mask" id="m-login">
  <div class="modal" style="width:520px">
    <div class="modal-hd"><h3>连小号 · 合规说明</h3><button class="x-close" onclick="Shell.closeModal('m-login')">×</button></div>
    <div class="modal-bd">
      <div class="notice info" style="margin:0 0 12px">
        <span class="n-title">本版未接入</span>采集走人在场的合规通道；页面不接收账号密码，也不把会话文件写入日志。
      </div>
      <div class="kv" style="grid-template-columns:96px minmax(0,1fr);font-size:12.5px">
        <dt>当前状态</dt><dd><span class="badge muted" id="loginState"><span class="dot"></span>未连接</span></dd>
        <dt>采集按钮</dt><dd>未连接时保持禁用，并给出原因</dd>
        <dt>凭据</dt><dd>不落页面、不进日志；接入后由合规通道管理会话</dd>
      </div>
      <div class="notice warn" style="margin:12px 0 0">
        <span class="n-title">红线</span>公开帖子随手标「自有」等于伪造授权，别这么干。
      </div>
    </div>
    <div class="modal-ft">
      <button class="btn ghost" onclick="Shell.closeModal('m-login')">知道了</button>
      <button class="btn primary" onclick="Shell.closeModal('m-login');Shell.openModal('m-help')">看使用说明</button>
    </div>
  </div>
</div>

'''
text = replace_between(text, '<!-- 登录弹窗 -->', '<!-- 帖子详情弹窗 -->', LOGIN)

POST = '''<!-- 帖子详情弹窗 -->
<div class="mask" id="m-post">
  <div class="modal" style="width:720px">
    <div class="modal-hd">
      <h3>帖子详情 · <span class="mono" id="postId" style="font-size:13px">—</span></h3>
      <span class="badge warn" id="postCopy" style="margin-left:6px">未知</span>
      <button class="x-close" onclick="Shell.closeModal('m-post')">×</button>
    </div>
    <div class="modal-bd">
      <div class="row" style="align-items:flex-start;gap:14px;flex-wrap:nowrap">
        <div id="postImage" style="width:150px;height:188px;flex:0 0 auto;background:#242429;border:1px solid #33333C;border-radius:6px;display:grid;place-items:center;font-size:10px;color:#8B8B96;text-align:center;line-height:1.6">缺封面<br><span id="postSize">—</span></div>
        <div style="flex:1;min-width:0">
          <div class="row" style="justify-content:space-between">
            <b id="postAccount" style="font-size:14px">—</b>
            <span class="hint">公开帖子 · 指标待补不补 0</span>
          </div>
          <div class="row tight" style="margin-top:6px">
            <span class="tag" id="postSizeTag">尺寸 —</span>
            <span class="tag" id="postDuration">时长 —</span>
            <span class="tag" id="postTemplate">模板 —</span>
          </div>
          <div class="hr"></div>
          <div class="label" style="margin-bottom:8px">基本信息</div>
          <div class="kv" style="grid-template-columns:72px minmax(0,1fr);font-size:12px">
            <dt>帖子编号</dt><dd class="mono" id="postExternal">—</dd>
            <dt>指纹</dt><dd class="mono" id="postFingerprint">—</dd>
            <dt>采集时间</dt><dd class="mono" id="postCollected">—</dd>
            <dt>重复状态</dt><dd id="postStatus">—</dd>
          </div>
        </div>
      </div>

      <div class="hr"></div>
      <div class="label" style="margin-bottom:8px">指标快照</div>
      <div class="grid g3" style="gap:10px">
        <div class="stat" style="padding:10px"><div class="stat-k">赞</div><div class="stat-v" style="font-size:18px" id="postLikes">待补</div></div>
        <div class="stat" style="padding:10px"><div class="stat-k">评论</div><div class="stat-v" style="font-size:18px" id="postComments">待补</div></div>
        <div class="stat" style="padding:10px"><div class="stat-k">播放</div><div class="stat-v" style="font-size:18px" id="postViews">待补</div></div>
      </div>
      <div class="hint" style="margin-top:6px">收藏和分享数 Instagram 不公开，这里不显示，也不按 0 处理。</div>

      <div class="hr"></div>
      <div class="grid g2" style="gap:12px">
        <div class="field">
          <label class="label">授权状态</label>
          <select class="select" id="postAuth" onchange="document.getElementById('postNoteHint').style.display=(this.value==='authorized'||this.value==='own')?'block':'none'">
            <option value="unknown">未知</option>
            <option value="reference">仅参考</option>
            <option value="authorized">已授权</option>
            <option value="own">自有</option>
          </select>
          <div class="hint">只标「仅参考」不用备注；标「已授权 / 自有」必须写来源。</div>
        </div>
        <div class="field">
          <label class="label">处理状态</label>
          <select class="select" id="postState" disabled title="处理状态字段本版未落库">
            <option>待补</option>
          </select>
          <div class="hint">处理状态字段本版未落库，先只维护版权。</div>
        </div>
      </div>
      <div class="field" style="margin-bottom:0">
        <label class="label">备注</label>
        <textarea class="textarea" id="postNote" style="min-height:60px" placeholder="授权来源、可用范围、到期时间…"></textarea>
        <div class="hint warn" id="postNoteHint" style="display:none">选「已授权 / 自有」必须写备注，否则存不了。公开帖子随手标「自有」等于伪造授权。</div>
      </div>
    </div>
    <div class="modal-ft">
      <button class="btn ghost" onclick="Shell.closeModal('m-post')">返回</button>
      <button class="btn primary" onclick="savePost()">保存版权</button>
    </div>
  </div>
</div>

'''
text = replace_between(text, '<!-- 帖子详情弹窗 -->', '<!-- 使用说明弹窗 -->', POST)

# 6. script
script_start = text.index('<script src="assets/shell.js"></script>')
script_end = text.index('</body>')
text = text[:script_start] + '<script src="assets/shell.js"></script>\n<script type="module" src="/src/pages/collect-ins.ts"></script>\n' + text[script_end:]

Path('web/collect-ins.html').write_text(text, encoding='utf-8')
print('written', len(text))
