"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const qa = query => Array.from(document.querySelectorAll(query));
  const {version, panels, review_id} = JSON.parse($("payload").textContent);
  const words = {
    progress:["复核进度","Review progress"], import:["导入记录","Import notes"], save:["保存记录","Save review"],
    export:["导出已确认数据","Export accepted"],approved:["已确认","Accepted"],revisit:["需重查","Recheck"],
    excluded:["排除","Excluded"],pending:["待复核","Pending"],incomplete:["提取不全","Incomplete"],
    all:["全部子图","All panels"],find:["搜索图名或文件","Search panels or files"],
    local:["本页在本机运行。关闭前请保存记录，原始文件不会被修改。","Works offline. Save the review before closing. Original files stay unchanged."],
    previous:["上一图","Previous panel"],next:["下一图","Next panel"],earlier:["上一页","Previous page"],later:["下一页","Next page"],
    original:["原图","Original"],overlay:["叠加图","Overlay"],opacity:["不透明度","Opacity"],
    reduce:["缩小","Zoom out"],enlarge:["放大","Zoom in"],fit:["适应窗口","Fit image"],
    loading:["正在载入图像","Loading image"],unavailable:["无法载入图像，请保留各子图文件夹。","Cannot load image. Keep panel folders beside this file."],
    empty:["这张图没有可用的复核图。请查看提取记录。","No overlay for this panel. Check the extraction record."],
    decision:["复核结论","Review"],guide:["核对刻度、单位、组名和端点后再确认。","Check axes, units, groups and endpoints before accepting."],
    failedHint:["提取不全，不能确认本图。可记录问题后重新提取。","Incomplete panels cannot be accepted. Note the issue and rerun extraction."],
    note:["备注","Notes"],noteHint:["例如，右侧误差棒被遮挡","Example: right cap obscured"],
    details:["来源与校准","Source and calibration"],readings:["读数","Readings"],
    rowHint:["点表格行定位原图。按住空格查看原图，拖动可移动放大的图片。表中数字按显示精度取舍，CSV 保留完整读数。","Select a row to locate it. Hold Space to see the original. Drag to pan. CSV keeps full precision."],
    cursor:["移动鼠标查看坐标","Hover for coordinates"],status:["复核状态","Status"],
    markers:["标记","markers"],series:["全部系列","All series"],rows:["行","rows"],page:["第","p."],pageEnd:["页",""],
    noMatches:["没有符合条件的图","No matching panels"],point:["标点","Points"],interval:["点估计与区间","Intervals"],
    curve:["曲线","Curve"],scatter:["散点","Scatter"],box:["箱线图","Box plot"],ribbon:["阴影带","Band"],bar:["柱状图","Bars"],
    matrix:["格内数字","Printed grid"],heatmap:["按色标估读","Color scale"],grid:["行 × 列","Rows × columns"],
    allCells:["全部格子","All cells"],legend:["色标刻度","Legend ticks"],cellState:["格子状态","Cell status"],
    gridGuide:["核对行列位置和空格。区分格内数值与底色所表示的量。","Check row and column order and blanks. Verify what the printed values and the fill each represent."],
    vector:["PDF 矢量","Vector PDF"],raster:["图像","Raster"],auto:["自动识别","Auto"],
    approvedOnly:["只有已确认的数据可导出。","Only accepted panels can be exported."],
    restored:["复核记录已导入","Review restored"],badReview:["记录与当前批次不符，或格式错误。未更改当前记录。","Invalid or unrelated review. Your current work is unchanged."],
    confirmImport:["导入会替换本页未保存的备注和选择。继续吗？","Replace unsaved notes and decisions?"],
    saved:["已生成复核记录，请保留下载的 JSON 文件。","Keep the downloaded JSON file to restore your review."],
    overlayLink:["复核图","Overlay"],originalLink:["原图","Original"],notReady:["加载复核图后再确认。","Wait for both images to load."],
    title:["读图复核","Chart review"],linear:["线性","linear"],log:["对数","log"],category:["类别","Category"],
    axes:["坐标轴","Axes"],input:["原文件","Source"],units:["单位","Units"],uncovered:["缺失横坐标","Missing X"],
    ambiguous:["多个候选值","Ambiguous X"],unknown:["未提供","Unspecified"],density:["放大后拖动图像","Drag to pan"],
    unsaved:["记录已更改，关闭页面前请保存。","Save before leaving."],
    noRows:["未取得读数。请核对源文件、刻度与图形设置。","No readings. Check the source, ticks and extraction settings."],
  };
  const cellStates={
    read:["读到数值","Read"], missing:["确认缺失","Missing"], blank:["待核空格","Check blank"],
    conflict:["标记冲突","Conflict"], ambiguous:["多种读法","Ambiguous"], unmatched:["无匹配色","Unmatched"],
    range_only:["仅有范围","Range only"],mixed:["颜色混杂","Mixed colors"],edge:["靠近色标端点","Near limit"]
  };
  const stateText = value => cellStates[value]?.[lang] ?? value;
  const columns = {category:"类别",series:"系列",shape:"形状",hollow:"空心",diameter_pt:"直径 (pt)",
    orientation:"方向",group:"分组",label:"标签",stat:"统计量",value:"数值",estimate:"点估计",low:"下限",high:"上限",
    y_low:"Y 下限",y_high:"Y 上限",x_low:"X 下限",x_high:"X 上限",y_mid:"中间值",mid_source:"中间值来源",
    err_low:"误差下限",err_high:"误差上限",err_plus:"正向长度",err_minus:"负向长度",segment_id:"段号",
    q1:"下四分位数",q3:"上四分位数",median:"中位数",whisker_low:"下须端",whisker_high:"上须端",
    point_id:"点号",sample_method:"取值方式",element_type:"图形",path_count:"绘制次数",
    row_index:"行号",column_index:"列号",row_label:"行名",column_label:"列名",column_group:"列分组",status:"读数状态",
    printed_value:"格内数值",printed_unit:"格式单位",annotation:"符号",printed_text:"原文",color_value:"按色标估读",
    color_match_low:"色标匹配下限",color_match_high:"色标匹配上限",color_distance:"色差",at_limit:"位于端点",
    color_quantity:"底色含义",cell_hex:"颜色",dominant_fraction:"主色占比",
    x_pixel:"X 像素",y_pixel:"Y 像素",x_pt:"X (pt)",y_pt:"Y (pt)",tip_pixel:"柱端像素",center_pixel:"中心像素"};
  let lang = navigator.language.toLowerCase().startsWith("zh") ? 0 : 1;
  const tr = key => words[key]?.[lang] ?? key;
  let current = 0, page = 0, chosen = null, dirty = false, toastTimer;
  const perPage = 30;
  let decisions = panels.map(p => ({id:p.id, status:"pending", note:""}));
  let filtered = [], seriesKey = -1, viewOrder = [], ready = false, failed = false;
  const active = () => panels[current];
  const node = (name, text, cls) => {
    const el = document.createElement(name);
    if (text !== undefined) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  const toast = text => {
    $("toast").textContent = text;
    $("toast").hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(()=> $("toast").hidden = true,4200);
  };
  const fmt = n => typeof n==="number" && Number.isFinite(n) ? Number(n.toPrecision(7)).toString() : String(n ?? "—");
  const pad = n => String(n).padStart(2,"0");
  const title = p => {
    const type = p.type === "points" ? "point" : p.type === "pdf-vector" ? "auto" : p.type;
    return [tr(p.vector ? "vector":"raster"),tr(type)].join(" · ");
  };
  function translate() {
    document.documentElement.lang = lang ? "en" : "zh-CN";
    document.title = "Graph Value Digitizer · " + tr("title");
    qa("[data-i]").forEach(el=> el.textContent=tr(el.dataset.i));
    qa("[data-placeholder]").forEach(el=>el.placeholder=tr(el.dataset.placeholder));
    qa("[data-hint]").forEach(el=>{
      el.title=tr(el.dataset.hint);
      el.setAttribute("aria-label",el.title);
    });
    $("version").textContent="v"+version;
    $("original").alt=tr("original");
    $("overlay").alt=tr("overlay");
    $("drawer").setAttribute("aria-label",tr("all"));
    $("language").textContent=lang ? "中文" : "EN";
    $("statusFilter").setAttribute("aria-label",tr("status"));
    $("series").setAttribute("aria-label",tr("series"));
  }
  function queue() {
    const done=decisions.filter(d=>d.status!=="pending").length;
    const accepted=decisions.filter(d=>d.status==="approved").length;
    const revisit=decisions.filter(d=>d.status==="revisit").length;
    $("count").textContent=done+" / "+panels.length;
    $("summary").textContent=tr("approved")+" "+accepted+"  ·  "+tr("revisit")+" "+revisit;
    $("progress").max=panels.length;
    $("progress").value=done;
    $("approved").disabled=accepted===0;
    const list=$("panels"), query=$("search").value.trim().toLowerCase(), filter=$("statusFilter").value;
    const scroll=list.scrollTop;
    list.replaceChildren();
    viewOrder=[];
    panels.forEach((p,i)=>{
      const status=decisions[i].status;
      if(filter==="incomplete" ? p.success : filter!=="all" && status!==filter) return;
      if(query && !(p.id+" "+p.source).toLowerCase().includes(query)) return;
      viewOrder.push(i);
      const item=node("button");
      item.setAttribute("aria-current",String(i===current));
      const text=node("div",undefined,"text");
      text.append(node("span",p.id,"label"),
                  node("span",tr(!p.success && status==="pending"?"incomplete":status)+" · "+p.record_count+" "+tr("rows"),"desc"));
      item.append(node("span",pad(i+1),"idx mono"),text,node("i",undefined,"dot "+(p.success?status:"incomplete")));
      item.title=p.id+" · "+p.source;
      item.onclick=()=> { select(i); drawer(false); };
      list.append(item);
    });
    if(!viewOrder.length) list.append(node("p",tr("noMatches"),"navfoot"));
    list.scrollTop=scroll;
    $("back").disabled=!viewOrder.some(i=>i<current);
    $("forward").disabled=!viewOrder.some(i=>i>current);
  }
  function drawer(open) {
    $("queue").classList.toggle("visible",open);
    $("shade").hidden=!open;
    $("drawer").setAttribute("aria-expanded",String(open));
  }
  function step(n) {
    const order=n<0 ? [...viewOrder].reverse() : viewOrder;
    const i=order.find(k=>(k-current)*n>0);
    if(i!==undefined)select(i);
  }
  function updateStatus() {
    const status=decisions[current].status;
    $("status").textContent=tr(status);
    $("status").className="tag "+status;
    qa("[data-status]").forEach(b=>{
      b.setAttribute("aria-pressed",String(b.dataset.status===status));
      b.disabled=b.dataset.status==="approved" && (!active().success||!ready||failed||!active().rows.length);
    });
    $("saveReview").title=dirty?tr("unsaved"):tr("save");
    $("saveReview").classList.toggle("dirty",dirty);
    queue();
  }
  function mark(value) {
    if(value==="approved" && (!ready || failed || !active().success || !active().rows.length)){
      toast(tr("notReady")); return;
    }
    decisions[current].status=value;
    dirty=true;
    updateStatus();
  }
  const messagesZH = [
    [/^([xy]): only two reference ticks\./i, (_,a)=>a.toUpperCase()+" 轴只有两个刻度。请核实比例尺，有第三个刻度时用它复查。"],
    [/^([xy]): reference pixels outside/i,(_,a)=>a.toUpperCase()+" 轴的参考刻度超出图像。请检查裁切范围和分辨率。"],
    [/^ROI extends/,"提取范围超出校准刻度，超出的读数需要单独核查。"],
    [/^(\d+) marker\(s\) outside/,(_,n)=>n+" 个标记位于校准刻度之外，请核查外推值。"],
    [/^(\d+) marker\(s\) lack at least one confirmed ([XY])/,(_,n,k)=>n+" 个标记缺少 "+k+" 轴方向的一个或两个端点，未确认的数值已留空。"],
    [/^([XY]) title contains (.+?)\. Its unit/,(_,a,v)=>a+" 轴标题含 "+v+"。读数保留原刻度，请核实单位和倍率。"],
    [/^Only two (left|right|bottom|top) labels\. (\d+) interior marks support the (log|linear)/,(_,s,n,t)=>({left:"左",right:"右",top:"上",bottom:"下"})[s]+"轴只有两个主刻度。"+n+" 个次刻度符合"+tr(t)+"间距，请按图复核。"],
    [/^Only two (.+) labels\./,"只有两个主刻度，无法独立检验线性比例尺。"],
    [/^Verify the box and median/,"请按图注确认箱体和中线的定义。须端不一定是最小值或最大值。"],
    [/^Unmatched box labels/,"部分箱体缺少组名，请按图中顺序核对。"],
    [/^Some whisker endpoints/,"未识别的须端留空。"],
    [/^Some intervals have/,"部分区间只有一端可见，另一端留空。"],
    [/^No unique centre line/,"部分位置无法确认中线，中间值留空。"],
    [/^(\d+) y_mid values use/,(_,n)=>n+" 个中间值涉及几何中点，不能直接用作均值。"],
    [/^(.+?): (\d+) unsupported and (\d+) ambiguous X positions/,(_,k,m,n)=>k+" 有 "+m+" 个横坐标无可用读数，另有 "+n+" 个存在多个候选值。"],
    [/^(\d+) blank, conflicting or ambiguous cell/,(_,n)=>n+" 个格子为空、读法不明或与缺失标记冲突，请核对原文。"],
    [/^(\d+) cells do not map/,(_,n)=>n+" 个格子无法按色标确定唯一数值，请核对刻度和格子位置。"],
    [/^Some row or column|^Row or column labels/,"缺少行名或列名，请核对行列编号。"],
    [/^Repeated column names/,"有重复列名，请补充列分组或保留列号。"],
    [/^Check white cells/,"请对照原图标明缺失格。确认没有缺失时也请填写空列表。"],
    [/^Near-endpoint colors/,"部分颜色靠近色标端点，可能超出刻度范围，读数已留空。"],
    [/^Exact endpoint colors/,"色标端点颜色可能已饱和，读数仅表示显示限值。"],
    [/^Two colorbar ticks/,"仅有两个色标刻度，请核实比例尺和另一处刻度。"],
    [/^Expected (\d+) (?:rows|records|cells), (?:recovered|found) (\d+)/,(_,a,b)=>"预计 "+a+" 行，实际提取 "+b+" 行。"],
    [/^No records extracted/,"没有读到数据，请核对裁切范围、颜色和遮罩。"],
    [/^No (?:records for series|markers for)(?::)? (.*)\./,(_,v)=>"未找到系列 "+v+" 的数据。"],
    [/^Bar count differs/,"柱子数量与组名不符，相应组名已留空。"],
    [/^Repeated marker shapes/,"发现重复的标记图形。请用散点模式另读标记中心，曲线可能是拟合线。"],
    [/^Excluded (\d+) possible boxed/,(_,n)=>"已排除 "+n+" 个疑似图例区域，请检查橙色遮罩。"],
    [/^FileNotFoundError/,"未找到输入文件。请核对清单中的路径。"],
    [/^Two positive/,"两个正刻度无法区分线性轴与对数轴，请手动标定。"],
    [/^Too few vector paths/,"未找到足够的矢量路径，请裁切后按像素读图。"],
    [/^Curves require both numeric/,"曲线需要两个数值轴，请补充缺失的刻度。"]
  ];
  function localMessage(text) {
    if(lang)return text;
    for(const [test,replacement] of messagesZH){
      const m=text.match(test);
      if(m)return typeof replacement==="string"?replacement:replacement(...m);
    }
    return text;
  }
  function info() {
    const p=active();
    $("name").textContent=p.id;
    $("serial").textContent=pad(current+1)+" / "+pad(panels.length);
    $("kind").textContent=title(p);
    const labels=[p.source];
    if (p.page)labels.push(tr("page")+" "+p.page+" "+tr("pageEnd"));
    if (p.metadata.unit)labels.push(p.metadata.unit);
    else if (p.metadata.x_unit||p.metadata.y_unit){
      if (p.metadata.x_unit) labels.push("X "+p.metadata.x_unit);
      if (p.metadata.y_unit) labels.push("Y "+p.metadata.y_unit);
    }
    $("source").textContent=labels.join("  ·  ");
    $("incomplete").hidden=p.success;
    document.querySelector(".guide").textContent=tr(p.success?(p.grid?"gridGuide":"guide"):"failedHint");
    const list=$("messages").querySelector("ul");
    list.replaceChildren();
    p.warnings.forEach(w=>{const item=node("li",localMessage(w));item.title=w;list.append(item);});
    for (const [key,coverage] of Object.entries(p.coverage)) {
      if(coverage.missing_x.length)list.append(node("li",key+" · "+tr("uncovered")+" "+coverage.missing_x.map(fmt).join(", ")));
      if(coverage.ambiguous_x.length)list.append(node("li",key+" · "+tr("ambiguous")+" "+coverage.ambiguous_x.map(fmt).join(", ")));
    }
    $("messages").classList.toggle("error",!p.success);
    $("messages").hidden=!list.children.length;
    $("links").replaceChildren();
    function link(file,text) {
      const a=node("a",text);
      a.href=p.folder+"/"+file;
      a.target="_blank";a.rel="noopener";
      $("links").append(a);
    }
    if(p.has_data) link("data.csv","CSV");
    link("result.json","JSON");
    if(p.has_original) link("panel.png",tr("originalLink"));
    if(p.has_overlay) link("verify.png",tr("overlayLink"));
    $("details").open=false;
    $("metadata").replaceChildren();
    const detail=(k,v)=> $("metadata").append(node("dt",k),node("dd",String(v)));
    detail(tr("input"),p.source);
    if(p.calibration)detail(tr("axes"),["x","y"].map(k=>k.toUpperCase()+" "+tr(p.numeric[k]?p.calibration[k+"_scale"]:"category")).join(" · "));
    if(p.grid){
      detail(tr("grid"),p.grid.join(" × "));
      detail(tr("cellState"), Object.entries(p.status_counts).map(([s,n])=>stateText(s)+" "+n).join(" · "));
    }
    if(p.colorbar)detail(tr("legend"),tr(p.colorbar.scale)+" · "+p.colorbar.ticks.map(t=>fmt(t[2])).join(", "));
    for(const [key,v] of Object.entries(p.metadata)){
      detail(key,typeof v==="object"?JSON.stringify(v):String(v));
    }
    $("note").value=decisions[current].note;
    $("review").scrollTop=0;
  }

  // All positions use pixels in the original rendered crop, including after zoom and pan.
  let scale=1, dx=0, dy=0, fitScale=1, held=false, alpha=100, drag=null, loadId=0;
  const viewport=$("viewport"), canvas=$("canvas");
  const size=()=>[$("original").naturalWidth,$("original").naturalHeight];
  const limit=(n,min,max)=>Math.max(min,Math.min(max,n));
  function offset(event){
    const b=viewport.getBoundingClientRect();
    return [event.clientX-b.left-viewport.clientLeft,event.clientY-b.top-viewport.clientTop];
  }
  function position(event){
    const [x,y]=offset(event);
    return [(x-dx)/scale,(y-dy)/scale];
  }
  function pin() {
    const point=active().points[chosen];
    $("pin").hidden=!point || !ready;
    if(point && ready){
      $("pin").style.left=(point[0]*scale)+"px";
      $("pin").style.top=(point[1]*scale)+"px";
    }
  }
  function paint(){
    if(!ready)return;
    const [width,height]=size().map(v=>v*scale);
    const w=viewport.clientWidth,h=viewport.clientHeight;
    dx=width<=w?(w-width)/2:limit(dx,w-width-10,10);
    dy=height<=h?(h-height)/2:limit(dy,h-height-10,10);
    canvas.style.width=width+"px";
    canvas.style.height=height+"px";
    canvas.style.transform="translate("+dx+"px,"+dy+"px)";
    $("zoomValue").textContent=Math.round(scale*100)+"%";
    $("resolution").textContent=size().join(" × ")+" px";
    $("minus").disabled=scale<=fitScale+.0001;
    $("plus").disabled=scale>=Math.max(8,fitScale*5)-.0001;
    pin();
  }
  function fit(){
    if(!ready)return;
    const [w,h]=size();
    fitScale=Math.max(.0001,Math.min((viewport.clientWidth-30)/w,(viewport.clientHeight-30)/h,1));
    scale=fitScale;
    paint();
  }
  function zoom(ratio,x=viewport.clientWidth/2,y=viewport.clientHeight/2){
    if(!ready)return;
    const next=limit(scale*ratio,fitScale,Math.max(8,fitScale*5));
    dx=x-(x-dx)*next/scale;
    dy=y-(y-dy)*next/scale;
    scale=next;
    paint();
  }
  function opacity(){
    const value=held?0:alpha;
    $("overlay").style.opacity=value/100;
    $("opacity").value=value;
    $("plain").setAttribute("aria-pressed",String(value===0));
    $("marked").setAttribute("aria-pressed",String(value>0));
  }
  async function loadPanel(){
    const id=++loadId, p=active();
    ready=false; failed=false; held=false; drag=null; alpha=100;
    opacity();
    canvas.hidden=true;
    $("resolution").textContent="";
    $("position").textContent=tr("cursor");
    $("empty").hidden=false;
    $("empty").textContent=tr("loading");
    for(const el of qa(".toolbar button,.toolbar input"))el.disabled=true;
    updateStatus();
    if(!p.has_original||!p.has_overlay){
      $("empty").textContent=tr("empty"); return;
    }
    const a=$("original"),b=$("overlay");
    a.src=p.folder+"/panel.png";
    b.src=p.folder+"/verify.png";
    try{
      await Promise.all([a.decode(),b.decode()]);
      if(id!==loadId)return;
      if(!a.naturalWidth || a.naturalWidth!==b.naturalWidth || a.naturalHeight!==b.naturalHeight)throw Error();
      $("empty").hidden=true;
      canvas.hidden=false;
      ready=true;
      for(const el of qa(".toolbar button,.toolbar input"))el.disabled=false;
      fit();
    }catch{
      if(id!==loadId)return;
      failed=true;
      $("empty").textContent=tr("unavailable");
      if(decisions[current].status==="approved")mark("revisit");
    }
    updateStatus();
  }
  function coordinate(t,a,b,scale){
    return scale==="log" ? Math.exp(Math.log(a)+t*(Math.log(b)-Math.log(a))) : a+t*(b-a);
  }
  function cellIndex(p,x,y){
    const row=p.cell_bounds.rows.findIndex(([a,b])=>a<=y&&y<b);
    const col=p.cell_bounds.columns.findIndex(([a,b])=>a<=x&&x<b);
    return row<0||col<0 ? null : row*p.grid[1]+col;
  }
  function readCursor(event){
    const [x,y]=position(event);
    const [w,h]=size();
    const p=active(), c=p.calibration;
    if(x<0||y<0||x>=w||y>=h||!ready){$("position").textContent=tr("cursor");return;}
    const parts=[Math.floor(x)+", "+Math.floor(y)+" px"];
    if(c){
      const tx=(x-c.x_pixel_min)/(c.x_pixel_max-c.x_pixel_min);
      const ty=(c.y_pixel_bottom-y)/(c.y_pixel_bottom-c.y_pixel_top);
      if(p.numeric.x)parts.push("X "+fmt(coordinate(tx,c.x_data_min,c.x_data_max,c.x_scale)));
      if(p.numeric.y)parts.push("Y "+fmt(coordinate(ty,c.y_data_min,c.y_data_max,c.y_scale)));
      if((p.numeric.x && (tx<0||tx>1)) || (p.numeric.y && (ty<0||ty>1)))parts.push(lang?"extrapolated":"超出标定区");
    }
    if(p.grid){
      const idx=cellIndex(p,x,y);
      if(idx!==null){
        const val=key=>p.rows[idx][p.columns.indexOf(key)];
        parts.push(val("row_label")||val("row_index"),val("column_group"),val("column_label")||val("column_index"));
        parts.push(val("status")==="read" ? (val("printed_text")||fmt(val("color_value"))) : stateText(val("status")));
      }
    }
    $("position").textContent=parts.filter(v=>v!=null&&v!=="").join("   ·   ");
  }
  viewport.onpointerdown=e=>{
    if(!ready||e.button!==0)return;
    viewport.setPointerCapture(e.pointerId);
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,left:dx,top:dy,moved:false};
  };
  viewport.onpointermove=e=>{
    readCursor(e);
    if(!drag||drag.id!==e.pointerId)return;
    const x=e.clientX-drag.x,y=e.clientY-drag.y;
    if(drag.moved||Math.hypot(x,y)>4){
      drag.moved=true;dx=x+drag.left;dy=y+drag.top;
      canvas.classList.add("dragging");paint();
    }
  };
  function stopDrag(){drag=null;canvas.classList.remove("dragging");}
  viewport.onpointercancel=stopDrag;
  viewport.onpointerup=e=>{
    if(!drag||drag.id!==e.pointerId)return;
    const click=!drag.moved;
    stopDrag();
    if(!click)return;
    const [x,y]=position(e);
    if(active().grid){
      const idx=cellIndex(active(),x,y);
      chooseRow(filtered.includes(idx)?idx:null,false);
      return;
    }
    let best=20/scale,index=null;
    for(const i of filtered){
      const pt=active().points[i];
      if(!pt)continue;
      const distance=Math.hypot(x-pt[0],y-pt[1]);
      if(distance<best){best=distance;index=i;}
    }
    chooseRow(index,false);
  };
  viewport.onpointerleave=()=>{$("position").textContent=tr("cursor");};
  viewport.addEventListener("wheel",e=>{
    if(!ready || !(e.ctrlKey || e.metaKey))return;
    e.preventDefault();zoom(e.deltaY<0?1.18:1/1.18,...offset(e));
  },{passive:false});
  new ResizeObserver(fit).observe(viewport);
  $("plain").onclick=()=>{alpha=0;opacity();};
  $("marked").onclick=()=>{alpha=100;opacity();};
  $("opacity").oninput=e=>{alpha=+e.target.value;opacity();};
  $("plus").onclick=()=>zoom(1.5);
  $("minus").onclick=()=>zoom(1/1.5);
  $("fitButton").onclick=fit;
  document.addEventListener("keydown",e=>{
    if(e.key==="Escape"){drawer(false);chooseRow(null,false);}
    if(["TEXTAREA","SELECT","INPUT","BUTTON","A","SUMMARY"].includes(e.target.tagName))return;
    if(e.code==="Space"){held=true;opacity();e.preventDefault();}
    else if(e.key==="ArrowRight")step(1);
    else if(e.key==="ArrowLeft")step(-1);
  });
  const release=()=>{held=false;opacity();};
  window.addEventListener("keyup",e=>{if(e.code==="Space")release();});
  window.addEventListener("blur",release);
  function table(){
    const p=active();
    const head=$("scroll").querySelector("thead"), body=$("scroll").querySelector("tbody");
    head.replaceChildren();body.replaceChildren();
    $("rows").textContent=filtered.length+" "+tr("rows");
    const pages=Math.ceil(filtered.length/perPage);
    $("earlier").disabled=page===0;
    $("later").disabled=page+1>=pages;
    $("pageNo").textContent=(pages?page+1:0)+" / "+pages;
    $("rowHint").textContent=tr(p.rows.length?"rowHint":"noRows");
    if(!p.rows.length)return;
    const h=node("tr");h.append(node("th","#"));
    p.columns.forEach((key,i)=>{
      const cell=node("th",!lang && columns[key]?columns[key]:key);
      cell.title=key;
      if(p.rows.slice(0,5).some(row=>typeof row[i]==="number"))cell.className="numeric";
      h.append(cell);
    });
    head.append(h);
    for(const idx of filtered.slice(page*perPage,(page+1)*perPage)){
      const r=node("tr");
      r.dataset.row=idx;
      r.tabIndex=0;
      r.classList.toggle("active",idx===chosen);
      r.append(node("td",idx+1));
      for(const [j,value] of p.rows[idx].entries()){
        const display=p.grid && p.columns[j]==="status" ? stateText(value) : fmt(value);
        const td=node("td",value===""?"—":display,typeof value==="number"?"numeric":"");
        if(p.grid && p.columns[j]==="status" && !["read","missing"].includes(value))td.className="uncertain";
        td.title=String(value??""); r.append(td);
      }
      r.onclick=()=>chooseRow(idx,true);
      r.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();chooseRow(idx,true);}};
      body.append(r);
    }
  }
  function chooseRow(index,recenter){
    chosen=index;
    const previous=page;
    if(index!==null)page=Math.floor(filtered.indexOf(index)/perPage);
    if(page!==previous)table();
    const row=qa("#scroll tbody tr").find(r=>Number(r.dataset.row)===index);
    qa("#scroll tbody tr").forEach(r=>r.classList.toggle("active",r===row));
    if(row && !recenter){
      const container=$("scroll");
      container.scrollTop+=row.getBoundingClientRect().top-container.getBoundingClientRect().top-container.clientHeight/2;
    }
    const p=active().points[index];
    if(p && recenter && ready){
      dx=viewport.clientWidth/2-p[0]*scale;dy=viewport.clientHeight/2-p[1]*scale;
      paint();
    }
    pin();
  }
  function filterRows(){
    const group=$("series").value,p=active();
    filtered=p.rows.map((_,i)=>i).filter(i=>!group||p.rows[i][seriesKey]===group);
    page=0;chosen=null;pin();table();$("scroll").scrollTop=0;
  }
  function setupRows(){
    const p=active();
    seriesKey=p.columns.indexOf(p.grid?"status":"series");
    const groups=seriesKey<0?[]:[...new Set(p.rows.map(r=>r[seriesKey]).filter(Boolean))];
    $("series").setAttribute("aria-label",tr(p.grid?"cellState":"series"));
    $("series").replaceChildren(new Option(tr(p.grid?"allCells":"series"),""));
    $("series").hidden=groups.length<2;
    groups.forEach(name=>$("series").add(new Option(p.grid?stateText(name)+" ("+p.status_counts[name]+")":name,name)));
    filterRows();
  }
  function select(i){
    current=i;
    chosen=null;
    info();setupRows();loadPanel();
    const row=$("panels").querySelector('[aria-current="true"]');
    if(row)row.scrollIntoView({block:"nearest"});
    window.scrollTo(0,0);
  }
  $("earlier").onclick=()=>{page--;table();$("scroll").scrollTop=0;};
  $("later").onclick=()=>{page++;table();$("scroll").scrollTop=0;};
  $("series").onchange=filterRows;

  function download(name,type,body){
    const link=node("a");
    const url=URL.createObjectURL(new Blob([body],{type}));
    link.href=url;link.download=name;
    document.body.append(link);link.click();link.remove();
    setTimeout(()=>URL.revokeObjectURL(url),5000);
  }
  function save(){
    const payload={format:1,review_id,version,panels:decisions};
    download("review-"+review_id.slice(0,10)+".json","application/json",JSON.stringify(payload,null,2));
    dirty=false;updateStatus();toast(tr("saved"));
  }
  function csvCell(value){
    if(value===null||value===undefined)return "";
    if(typeof value==="number")return String(value);
    let s=String(value);
    // Do not let free-text identifiers and notes become spreadsheet formulas.
    if(/^[\s\uFEFF]*[=+@-]/.test(s))s="'"+s;
    return '"'+s.replaceAll('"','""')+'"';
  }
  function exportAccepted(){
    const selected=panels.filter((p,i)=>p.success && p.rows.length && decisions[i].status==="approved");
    if(!selected.length){toast(tr("approvedOnly"));return;}
    const extra=["review_panel","review_source","review_page","review_type","review_note","review_sha256"];
    const meta=[...new Set(selected.flatMap(p=>Object.keys(p.metadata)))];
    const fields=[...new Set(selected.flatMap(p=>p.columns))];
    const unique=new Set(fields);
    function uniqueKey(k){while(unique.has(k))k="_"+k;unique.add(k);return k;}
    const header=[...extra.map(uniqueKey),...meta.map(k=>uniqueKey("meta_"+k)),...fields];
    const output=[header.map(csvCell).join(",")];
    for(const p of selected){
      const note=decisions[panels.indexOf(p)].note;
      const prefix=[p.id,p.source,p.page,p.type,note,p.source_sha256];
      for(const k of meta){
        const v=Object.hasOwn(p.metadata,k)?p.metadata[k]:null;
        prefix.push(v && typeof v==="object"?JSON.stringify(v):v);
      }
      const map=fields.map(k=>p.columns.indexOf(k));
      for(const row of p.rows)output.push([...prefix,...map.map(i=>i===-1?null:row[i])].map(csvCell).join(","));
    }
    download("accepted-"+review_id.slice(0,10)+".csv","text/csv;charset=utf-8","\uFEFF"+output.join("\r\n")+"\r\n");
  }
  async function restore(file){
    if(!file)return;
    try{
      const saved=JSON.parse((await file.text()).replace(/^\uFEFF/,""));
      if(saved.review_id!==review_id || saved.format!==1 || !Array.isArray(saved.panels) || saved.panels.length!==panels.length)throw Error();
      const candidate=saved.panels.map(({id,status,note},i)=>{
        if(id!==panels[i].id || !["pending","approved","revisit","excluded"].includes(status)
          || typeof note!=="string" || (status==="approved" && (!panels[i].success||!panels[i].has_overlay||!panels[i].rows.length)))throw Error();
        return {id,status,note};
      });
      if(dirty && !confirm(tr("confirmImport")))return;
      decisions=candidate;dirty=false;select(current);toast(tr("restored"));
    }catch{toast(tr("badReview"));}
  }
  $("language").onclick=()=>{lang=1-lang;translate();select(current);};
  $("drawer").onclick=()=>drawer(!$("queue").classList.contains("visible"));
  $("shade").onclick=()=>drawer(false);
  $("search").oninput=queue;
  $("statusFilter").onchange=queue;
  $("note").oninput=e=>{decisions[current].note=e.target.value; dirty=true;
    $("saveReview").classList.add("dirty");$("saveReview").title=tr("unsaved");};
  $("back").onclick=()=>step(-1);
  $("forward").onclick=()=>step(1);
  qa("[data-status]").forEach(el=>el.onclick=()=>mark(el.dataset.status));
  $("saveReview").onclick=save;
  $("approved").onclick=exportAccepted;
  $("import").onclick=()=>$("file").click();
  $("file").onchange=e=>{const file=e.target.files[0];e.target.value="";restore(file);};
  window.addEventListener("beforeunload",e=>{if(dirty){e.preventDefault();e.returnValue="";}});
  translate();
  select(0);
})();
