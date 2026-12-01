from pathlib import Path

src = Path('app/ui-v0.2/collect-tiktok.html').read_text(encoding='utf-8')

STATS = '''  <div style="display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;margin-bottom:14px">
    <div class="stat"><div class="stat-k">采集条目</div><div class="stat-v" id="tkTotal">—<small>条</small></div><div class="stat-sub" id="tkTotalSub">—</div></div>
    <div class="stat"><div class="stat-k">保留</div><div class="stat-v" id="tkKept">—<small>条</small></div><div class="stat-sub">判重 + 配额后保留</div></div>
    <div class="stat"><div class="stat-k">封面覆盖</div><div class="stat-v" id="tkCover">—<small>/—</small></div><div class="stat-sub">本地封面 · 不补占位图</div></div>
    <div class="stat"><div class="stat-k">缺封面</div><div class="stat-v" id="tkNoCover">—<small>条</small></div><div class="stat-sub">缺封面按实留白</div></div>
    <div class="stat"><div class="stat-k">四类计数</div><div class="stat-v" id="tkDuplicate">—</div><div class="stat-sub" id="tkCountsSub">保留 / 判重 / 配额 / 降级</div></div>
  </div>

'''

ITEMS = '''    <!-- 采集条目 -->
    <div data-pane-group="tk" data-pane="items">
      <div id="tkTableView">
      <div class="tbl-wrap">
        <table class="tbl" id="tkTable">
          <thead><tr><th>视频</th><th>作者</th><th>类目 · 商品</th><th class="num">播放 · 赞</th><th class="num">互动率</th><th>状态</th><th>发布</th></tr></thead>
          <tbody id="tkRows"></tbody>
        </table>
      </div>
      <div class="card-ft">
        <span class="hint">「缺封面 / 临时首帧」是入库时的来源标记；缺封面显示「缺封面」，不补占位图。</span>
      </div>
      </div>

      <div id="tkCardView" style="display:none">
        <div class="card-bd">
          <div class="grid g4" id="tkCards" style="gap:10px"></div>
          <div class="hint" style="margin-top:10px">卡片视图只显示封面、标题与三项指标；缺封面「不补占位图 / SNAPSHOT ONLY」。</div>
        </div>
      </div>

      <div class="pager"><span id="tkPager">共 0 条</span></div>
    </div>

'''

LIBRARY = '''    <!-- 素材库 -->
    <div class="card-bd" data-pane-group="tk" data-pane="library" style="display:none">
      <div class="notice info" style="margin-bottom:12px">
        <span class="n-title">素材库</span>采集条目里已下载到本地的封面都在这一屏；点开看大图，原片去 TikTok，只做学习参考。
      </div>
      <div class="grid g4" id="tkLibrary" style="gap:10px"></div>
      <div class="hint" style="margin-top:10px">缺图不补占位图；点开大图只做识别，不当官方封面或发布素材。</div>
    </div>

'''

KEYWORDS = '''    <!-- 关键词组 -->
    <div data-pane-group="tk" data-pane="keywords" style="display:none">
      <div class="card-bd" style="padding:12px 16px;display:flex;align-items:center;gap:10px">
        <span class="hint">按关键词分组跑轮次；本版未建关键词表，先显示空态，不写演示数据。</span>
        <button class="btn sm" style="margin-left:auto" onclick="Shell.openModal('m-kw')">＋ 新建关键词组</button>
      </div>
      <div class="card-bd"><div class="empty">暂无关键词组</div></div>
    </div>

'''

INBOX = '''    <!-- 快照收件箱 -->
    <div class="card-bd" data-pane-group="tk" data-pane="inbox" style="display:none">
      <div class="notice info">
        <span class="n-title">收件箱</span>本版只支持浏览器选择 JSON 导入；导入前不写库，失败记录不补 0。
      </div>
      <div class="row" style="justify-content:space-between;margin-bottom:10px">
        <div class="row" style="gap:10px">
          <b>快照文件</b>
          <span class="badge muted" id="tkInboxHint">未选择文件</span>
        </div>
        <div class="row tight">
          <button class="btn sm ghost" onclick="rerunDedupe()">重跑去重</button>
          <button class="btn sm primary" onclick="Shell.openModal('m-import')">导入快照</button>
        </div>
      </div>
      <div class="tbl-wrap">
        <table class="tbl">
          <thead><tr><th>文件</th><th>大小</th><th>状态</th><th>修改时间</th><th>说明</th><th></th></tr></thead>
          <tbody id="tkInboxRows"><tr><td colspan="6" class="tbl-empty">还没有导入过快照</td></tr></tbody>
        </table>
      </div>
      <div class="hint" style="margin-top:10px">再次导入同一文件按编号更新原记录，不新增行；导入结果给四类计数。</div>
    </div>

'''

IMPORT = '''<!-- 导入快照 -->
<div class="mask" id="m-import">
  <div class="modal" style="width:660px">
    <div class="modal-hd"><h3>导入快照</h3><button class="x-close" onclick="Shell.closeModal('m-import')">×</button></div>
    <div class="modal-bd">
      <div class="field">
        <label class="label">选择快照文件<span class="req">*</span></label>
        <input class="input" type="file" id="importFile" accept=".json,application/json">
        <div class="hint">支持 JSON 数组或 {"items": [...]}；只存元数据与封面，不下载原片。</div>
      </div>
      <div class="grid g2" style="gap:10px">
        <div class="field">
          <label class="label">关键词（可选）</label>
          <input class="input" id="importKw" placeholder="只用于归组，不覆盖快照内字段">
        </div>
        <div class="field">
          <label class="label">只导前 N 条（0 = 全部）</label>
          <input class="input mono" id="importLimit" value="0">
        </div>
      </div>
      <div class="notice" style="margin:0">导入后先看四类计数：保留 / 判重命中 / 配额剔除 / 降级（缺指纹）。缺封面不补占位图。</div>
    </div>
    <div class="modal-ft">
      <button class="btn ghost" onclick="Shell.closeModal('m-import')">取消</button>
      <button class="btn primary" onclick="doImport()">开始导入</button>
    </div>
  </div>
</div>

'''

def replace_between(text: str, start_marker: str, end_marker: str, replacement: str) -> str:
    start = text.index(start_marker)
    end = text.index(end_marker, start)
    return text[:start] + replacement + text[end:]

# 1. stats
text = replace_between(src, '  <div style="display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;margin-bottom:14px">',
                       '  <div class="card" style="margin-top:0">', STATS)
# 2. items 3. library 4. keywords 5. inbox
text = replace_between(text, '    <!-- 采集条目 -->', '    <!-- 素材库 -->', ITEMS)
text = replace_between(text, '    <!-- 素材库 -->', '    <!-- 关键词组 -->', LIBRARY)
text = replace_between(text, '    <!-- 关键词组 -->', '    <!-- 快照收件箱 -->', KEYWORDS)
text = replace_between(text, '    <!-- 快照收件箱 -->', '</main>', INBOX)
# 6. import modal
text = replace_between(text, '<!-- 导入快照 -->', '<!-- 新建关键词组 -->', IMPORT)
# 7. lightbox stage
text = text.replace(
    '<div style="width:300px;height:400px;background:#242429;border:1px solid #33333C;border-radius:8px;display:grid;place-items:center;font-size:11px;color:#8B8B96;text-align:center;line-height:1.8">大图占位<br><span id="lbSize">1080×1920</span></div>',
    '<div id="lbStage" style="width:300px;height:400px;background:#242429;border:1px solid #33333C;border-radius:8px;display:grid;place-items:center;font-size:11px;color:#8B8B96;text-align:center;line-height:1.8">缺封面<br><span id="lbSize">—</span></div>')
text = text.replace('<span class="dim mono" id="lbMeta" style="font-size:11px">@aurora.home.us · 07-12</span>',
                    '<span class="dim mono" id="lbMeta" style="font-size:11px">—</span>')
# 8. tabs counts + shown + chips keys + export
text = text.replace('采集条目<span class="n">21</span>', '采集条目<span class="n" id="tkCountItems">—</span>')
text = text.replace('素材库<span class="n">21</span>', '素材库<span class="n" id="tkCountLibrary">—</span>')
text = text.replace('关键词组<span class="n">3</span>', '关键词组<span class="n">0</span>')
text = text.replace('快照收件箱<span class="n">2</span>', '快照收件箱<span class="n">0</span>')
text = text.replace('<span class="hint" id="tkShown" style="margin-left:auto">显示 8 条</span>',
                    '<span class="hint" id="tkShown" style="margin-left:auto">显示 0 条</span>')
text = text.replace('data-f="保留"', 'data-f="kept"')
text = text.replace('data-f="配额"', 'data-f="quota_dropped"')
text = text.replace('data-f="重复"', 'data-f="duplicate"')
text = text.replace('data-f="缺封面"', 'data-f="missing_cover"')
text = text.replace('data-f="有封面"', 'data-f="has_cover"')
text = text.replace('data-f="有商品卡"', 'data-f="has_goods"')
text = text.replace('onclick="Shell.export(\'tiktok-collect\')"', 'onclick="exportCsv()"')
# 9. script block
script_start = text.index('<script src="assets/shell.js"></script>')
script_end = text.index('</body>')
text = text[:script_start] + '<script src="assets/shell.js"></script>\n<script type="module" src="/src/pages/collect-tiktok.ts"></script>\n' + text[script_end:]

Path('web/collect-tiktok.html').write_text(text, encoding='utf-8')
print('written', len(text))
