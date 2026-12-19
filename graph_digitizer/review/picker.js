"use strict";
(()=>{
  const $=id=>document.getElementById(id);
  const all=s=>Array.from(document.querySelectorAll(s));
  const src=JSON.parse($("source-info").textContent), [width,height]=src.image_size;
  const img=$("original"), view=$("view"), ctx=view.getContext("2d"), lens=$("lens").getContext("2d",{willReadFrequently:true});
  const words={
    load:["导入草稿","Load draft"],save:["保存草稿","Save draft"],exportJob:["导出配置","Export job"],
    station:["离线标定与取点","OFFLINE CALIBRATION"],mode:["读图方式","Read as"],
    points:["手动取点","Marked points"],interval:["点和区间","Intervals"],curve:["按颜色提曲线","Curve by color"],
    scatter:["按颜色提散点","Scatter by color"],bar:["按颜色提柱形","Bars by color"],
    undo:["撤销","Undo"],redo:["重做","Redo"],marks:["标记","Marks"],
    plus:["放大","Zoom in"],minus:["缩小","Zoom out"],fit:["适应窗口","Fit"],
    select:["单击选择像素，拖动平移。用方向键移动选点。","Click a pixel, drag to pan. Use arrow keys to adjust a selection."],
    move:["移动鼠标查看坐标和颜色","Hover for position and color"],
    xTick:["X 刻度","X ticks"],yTick:["Y 刻度","Y ticks"],data:["数据","Data"],
    scale:["比例尺","Scale"],linear:["线性","Linear"],log:["对数","Log"],unit:["单位（可选）","Unit (optional)"],
    orientation:["方向","Direction"],horizontal:["水平","Horizontal"],vertical:["垂直","Vertical"],
    baseline:["柱形起点值","Bar baseline"],center:["中心","Center"],start:["端点 1","End 1"],end:["端点 2","End 2"],
    add:["加入","Add"],cancel:["取消选点","Clear pick"],holdOut:["留作独立核对","Reserve as a check"],
    savedItems:["已加入","Recorded"],next:["保存配置后","After exporting"],
    instructions:["在原图目录运行命令。把 panel.png 换成原图文件名，核对结果与叠加图。",
      "Run in the image folder. Replace panel.png with the source filename and check the overlay."],
    chooseTick:["点原图的刻度线，输入该刻度的值并加入。拖动平移，用方向键微调选点。",
      "Select a tick mark, enter its value and add it. Drag to pan. Nudge a pick with arrow keys."],
    choosePoint:["选中数据点中心，可输入名称。每次选点后点击加入。",
      "Pick a data point and optionally give it a name. Add each point separately."],
    chooseEnd:["先选中心，再选择端点按钮并点图。只看见一端时可只标这一端。",
      "Pick the center, then choose an end button and mark it on the image. One visible end is enough."],
    chooseColor:["每个系列选择一个实色像素，避开抗锯齿边缘和图例。提取后要检查叠加图。",
      "Choose a solid interior pixel per series. Avoid edges and legends. Check the resulting overlay."],
    markName:["点名（可选）","Point label (optional)"],seriesName:["系列名","Series name"],
    tickValue:["刻度值","Tick value"],press:["按 Enter 加入。按 Esc 取消选点。","Enter adds a mark. Esc clears a pick."],
    noMarks:["这里会列出本栏已加入的标记。","Recorded marks for this tab appear here."],
    remove:["删除标记","Delete mark"],find:["定位","Locate"],test:["独立核对","Check"],fitLabel:["标定","Fit"],
    needTicks:["至少需要两个标定刻度","Mark two or more ticks"],badNumber:["请输入有限数字。","Enter a finite number."],
    offImage:["请在原图中选点。","Pick inside the image."],distinct:["刻度坐标和值均不能重复。","Use distinct positions and values."],
    order:["刻度值要依次递增或递减。","Tick values must increase or decrease consistently."],
    positive:["对数轴的数值必须大于 0。","Log axes require positive values."],
    residual:["刻度偏差超过 2 像素","Tick error exceeds 2 px"],deviation:["最大偏差","Max error"],
    weak:["只有两个刻度，请另核对比例尺","Two ticks only. Confirm scale."],
    invalid:["草稿与图片不符或文件格式错误，原有标记已保留。","Wrong image or invalid draft. Existing marks were kept."],
    badMark:["请检查当前标记。","Check the selected mark."],needData:["至少加入一个数据标记。","Record at least one data mark."],
    needEnd:["至少选择一个可见端点。","Select at least one visible endpoint."],
    bracket:["两个端点必须分开，中心应在它们之间。","Endpoints must be distinct and bracket the center."],
    sameEnd:["单个端点不能与中心重合。","A single endpoint must differ from the center."],
    duplicateSeries:["请给每个系列不同的名称。","Use a different name for each series."],
    pending:["请先加入或取消当前选点。","Add or clear the active mark first."],
    changeMode:["切换读图方式会移除数据标记，保留刻度。继续吗？","Changing mode clears data marks but keeps the ticks. Continue?"],
    replace:["导入草稿会替换当前标记。继续吗？","Replace current marks with the saved draft?"],
    saved:["已生成草稿，重新打开本页后可导入。","Draft saved. Reopen this page to import it."],
    loaded:["已导入草稿。","Draft restored."],exported:["已生成提取配置。请用原图运行下方命令。","Job exported. Use the command below with the original image."],
    failed:["图片无法加载，请从原图重新生成页面。","Image unavailable. Regenerate this page."],
    adjust:["方向键移动 1 像素，按住 Shift 移动 0.1 像素。","Arrow keys move 1 px. Hold Shift for 0.1 px."],
    outside:["超出标定区","Outside ticks"],empty:["点选图像后可调整像素位置。","Click a location to refine its coordinates."],
    unsaved:["标记尚未保存。","Unsaved marks."]
  };
  let en=Number(!navigator.language.toLowerCase().startsWith("zh"));
  const tr=k=>words[k]?.[en]??k;
  const fmt=n=>Number.isFinite(n)?String(Number(n.toPrecision(7))):"—";
  const round=n=>Math.round(n*10)/10;
  const clip=(n,a,b)=>Math.max(a,Math.min(b,n));
  const colors={x:"#1e64ba",y:"#8351b2",data:"#00775f",pending:"#d45a10"};
  let s={mode:"points",orientation:"horizontal",baseline:"0",x:"linear",y:"linear",xUnit:"",yUnit:"",items:[]};
  let tab="x",part="center",pick={},chosen=null,preview=null,dirty=false,ready=false,showMarks=true,timer;
  let home=1,zoom=1,dx=0,dy=0,drag=null,w=1,h=1;
  const past=[],future=[];
  const fitAxis=a=>PickMath.fit(s.items,a,s[a]);
  const interval=()=>tab==="data"&&s.mode==="interval";
  const isColor=()=>!["points","interval"].includes(s.mode);
  const pending=()=>Object.keys(pick).length>0;
  const rgb=t=>"rgb("+t.join(",")+")";
  const message=(text,warn=false)=>{$("info").textContent=text;$("info").classList.toggle("warning",warn);};
  function toast(text){clearTimeout(timer);$("toast").textContent=text;$("toast").hidden=false;timer=setTimeout(()=>$("toast").hidden=true,4200);}
  function copy(v){return JSON.parse(JSON.stringify(v));}
  function remember(){
    past.push(copy(s)); if(past.length>100)past.shift();future.length=0;dirty=true;
  }
  function change(fn){remember();fn();redraw();}
  function cancel(){
    part="center";pick={};chosen=null;$("entry").value="";$("held").checked=false;
    $("xp").value=$("yp").value="";
  }
  function uncommitted(){
    if(pending()||$("entry").value.trim()){toast(tr("pending"));return true;}
    return false;
  }
  function travel(from,to){
    if(pending()){cancel();redraw();return;}
    if(!from.length)return;
    to.push(copy(s));s=from.pop();dirty=true;cancel();redraw();
  }

  // Fit to the source, not the calibration view with margins and ruler lines.
  const screen=p=>[dx+(p.x+.5)*zoom,dy+(p.y+.5)*zoom];
  function pixel(e){
    const box=view.getBoundingClientRect();
    const u=e.clientX-box.left,v=e.clientY-box.top;
    const x=(u-dx)/zoom,y=(v-dy)/zoom;
    if(!ready||x<0||y<0||x>=width||y>=height)return null;
    return {x:clip(round(x-.5),0,width-1),y:clip(round(y-.5),0,height-1)};
  }
  function fit(retain=false){
    if(!ready)return;
    const prior={x:(w/2-dx)/zoom,y:(h/2-dy)/zoom,ratio:zoom/home};
    const rect=view.getBoundingClientRect(),ratio=window.devicePixelRatio||1;
    w=rect.width;h=rect.height;
    view.width=Math.max(1,Math.round(w*ratio));view.height=Math.max(1,Math.round(h*ratio));
    ctx.setTransform(ratio,0,0,ratio,0,0);
    home=Math.min((w-24)/width,(h-24)/height);zoom=home;
    if(retain && prior.ratio>1.001){
      zoom=home*prior.ratio;dx=w/2-prior.x*zoom;dy=h/2-prior.y*zoom;
    }else{dx=(w-width*zoom)/2;dy=(h-height*zoom)/2;}
    paint();
  }
  function magnify(factor,x=w/2,y=h/2){
    const z=clip(zoom*factor,home*.5,Math.max(30,home*10));
    dx=x-(x-dx)*z/zoom;dy=y-(y-dy)*z/zoom;zoom=z;paint();
  }
  function line(x,y,x2,y2,col,dash=false){
    ctx.save();ctx.strokeStyle=col;ctx.lineWidth=1.6;ctx.beginPath();
    if(dash)ctx.setLineDash([4,5]);ctx.moveTo(x,y);ctx.lineTo(x2,y2);ctx.stroke();ctx.restore();
  }
  function drawPoint(p,label,col,active=false){
    const [x,y]=screen(p);
    if(x< -12||y< -12||x>w+12||y>h+12)return;
    ctx.beginPath();ctx.arc(x,y,active?8:5,0,2*Math.PI);
    ctx.strokeStyle="white";ctx.lineWidth=4;ctx.stroke();ctx.strokeStyle=col;ctx.lineWidth=2;ctx.stroke();
    if(active){
      line(x-13,y,x-3,y,col);line(x+3,y,x+13,y,col);line(x,y-13,x,y-3,col);line(x,y+3,x,y+13,col);
    }
    if(label){
      const txt=String(label).slice(0,23);
      ctx.font='600 12px "Segoe UI",sans-serif';const rw=ctx.measureText(txt).width+10;
      const left=clip(x+9,0,w-rw),top=y<25?y+8:y-24;
      ctx.fillStyle=col;ctx.fillRect(left,top,rw,18);ctx.fillStyle="white";ctx.fillText(txt,left+5,top+13);
    }
  }
  function intervalLine(p,col){
    const horizontal=s.orientation==="horizontal";
    const [x,y]=screen(p);
    for(const v of [p.start,p.end]){
      if(!Number.isFinite(v))continue;
      const [a,b]=screen(horizontal?{x:v,y:p.y}:{x:p.x,y:v});
      line(x,y,a,b,col);
      if(horizontal)line(a,b-7,a,b+7,col);else line(a-7,b,a+7,b,col);
    }
  }
  function paint(){
    if(!ready)return;
    ctx.clearRect(0,0,w,h);ctx.imageSmoothingEnabled=zoom<2;ctx.imageSmoothingQuality="high";
    ctx.drawImage(img,dx,dy,width*zoom,height*zoom);
    $("zoom").textContent=Math.round(zoom*100)+"%";
    if(showMarks){
      s.items.forEach((p,i)=>{
        const [x,y]=screen(p),tick=p.kind!=="data",col=colors[p.kind];
        if(tick && (tab===p.kind||chosen===i)){
          if(p.kind==="x")line(x,0,x,h,col+"78",true);
          else line(0,y,w,y,col+"78",true);
        }
        if(!tick&&s.mode==="interval")intervalLine(p,col);
        const text=tick?p.kind.toUpperCase()+" "+fmt(p.value)+(p.check?" ✓":""):p.label;
        drawPoint(p,tab===p.kind||chosen===i?text:"",col,chosen===i);
      });
    }
    if(pick.center&&interval()){
      const a=s.orientation==="horizontal"?"x":"y";
      intervalLine({...pick.center,start:pick.start?.[a],end:pick.end?.[a]},colors.pending);
    }
    for(const [k,p] of Object.entries(pick))drawPoint(p,"",colors.pending,k===part);
  }
  function lensAt(p){
    const n=117;
    lens.fillStyle="#edf3f0";lens.fillRect(0,0,n,n);
    if(!p){$("chip").style.background="#eef3f1";$("rgb").textContent="RGB";return null;}
    const x=Math.round(p.x),y=Math.round(p.y);
    lens.imageSmoothingEnabled=false;lens.drawImage(img,x-6,y-6,13,13,0,0,n,n);
    const rgb0=Array.from(lens.getImageData(58,58,1,1).data.slice(0,3));
    lens.lineWidth=3;lens.strokeStyle="#fff";lens.strokeRect(53.5,53.5,10,10);
    lens.strokeStyle="#d34811";lens.lineWidth=1;lens.strokeRect(53.5,53.5,10,10);
    $("chip").style.background=rgb(rgb0);$("rgb").textContent=rgb0.join(", ");
    return rgb0;
  }
  function readout(p){
    if(!p){$("cursor").textContent=tr("move");return;}
    const parts=[fmt(p.x)+", "+fmt(p.y)+" px"];
    let outside=false;
    for(const axis of ["x","y"]){
      const f=fitAxis(axis);
      if(f.error)continue;
      parts.push(axis.toUpperCase()+" "+fmt(f.valueAt(p[axis])));
      outside=outside||f.outside(p[axis]);
    }
    if(outside)parts.push(tr("outside"));
    $("cursor").textContent=parts.join("  ·  ");
  }
  function locate(p,update=true){
    if(!p)return;
    pick[part]=p;chosen=null;
    if(update){$("xp").value=p.x;$("yp").value=p.y;}
    readout(p);lensAt(p);paint();pendingUI();message(tr("adjust"));
  }
  view.onpointerdown=e=>{
    if(!ready||e.button!==0)return;
    view.focus({preventScroll:true});view.setPointerCapture(e.pointerId);
    drag={x:e.clientX,y:e.clientY,pid:e.pointerId,dx,dy,moved:false};
  };
  view.onpointermove=e=>{
    if(drag&&drag.pid===e.pointerId){
      const ax=e.clientX-drag.x,ay=e.clientY-drag.y;
      if(drag.moved||Math.hypot(ax,ay)>4){
        drag.moved=true;dx=drag.dx+ax;dy=drag.dy+ay;
        view.classList.add("dragging");paint();
      }
    }
    preview=pixel(e);readout(preview);
    if(!pick[part])lensAt(preview);
  };
  function stop(){drag=null;view.classList.remove("dragging");}
  view.onpointercancel=stop;
  view.onpointerup=e=>{
    if(!drag||drag.pid!==e.pointerId)return;
    const mark=!drag.moved;stop();if(mark)locate(pixel(e));
  };
  view.onpointerleave=()=>{preview=null;readout(pick[part]);lensAt(pick[part]);};
  view.addEventListener("wheel",e=>{
    if(!e.ctrlKey&&!e.metaKey)return;
    e.preventDefault();magnify(e.deltaY<0?1.2:1/1.2,e.offsetX,e.offsetY);
  },{passive:false});
  view.onkeydown=e=>{
    if(e.key==="Enter"){$("entry").focus();return;}
    if(!pick[part]||!["ArrowLeft","ArrowRight","ArrowUp","ArrowDown"].includes(e.key))return;
    e.preventDefault();
    const step=e.shiftKey ? .1 : 1;
    const {x,y}=pick[part];
    locate({x:clip(round(x+step*((e.key==="ArrowRight")-(e.key==="ArrowLeft"))),0,width-1),
            y:clip(round(y+step*((e.key==="ArrowDown")-(e.key==="ArrowUp"))),0,height-1)});
  };
  $("fit").onclick=()=>fit();$("plus").onclick=()=>magnify(1.5);$("minus").onclick=()=>magnify(1/1.5);
  $("marks").onclick=()=>{showMarks=!showMarks;$("marks").setAttribute("aria-pressed",String(showMarks));paint();};

  function pendingUI(){
    $("add").disabled=!ready||!pick.center;
    $("save").disabled=!ready;
    $("dismiss").disabled=!pending()&&!$("entry").value;
    $("undo").disabled=!past.length&&!pending();
    $("redo").disabled=!future.length||pending();
    all("[data-part]").forEach(b=>{
      b.setAttribute("aria-pressed",String(b.dataset.part===part));
      b.classList.toggle("set",!!pick[b.dataset.part]);
    });
  }
  function fitInfo(a){
    const f=fitAxis(a),t=$(a+"Result");
    t.className=f.error?(f.error==="needTicks"?"":"warning"):f.weak?"":"ok";
    if(f.error)t.textContent=tr(f.error)+(f.residual!=null?" · "+fmt(f.residual)+" px":"");
    else t.textContent=f.weak?tr("weak"):tr("deviation")+" "+fmt(Math.round(f.residual*100)/100)+" px";
    return f;
  }
  function errorHint(){
    for(const a of ["x","y"]){
      const f=fitAxis(a);if(f.error)return a.toUpperCase()+" · "+tr(f.error);
    }
    try{PickMath.job(s,src);return "";}catch(e){return tr(e.message);}
  }
  function list(){
    const el=$("list");el.replaceChildren();
    const marks=s.items.map((m,i)=>[m,i]).filter(([m])=>m.kind===tab);
    $("count").textContent=marks.length;
    if(!marks.length){
      const p=document.createElement("p");p.textContent=tr("noMarks");el.append(p);return;
    }
    const axes={x:fitAxis("x"),y:fitAxis("y")};
    for(const [t,i] of marks.slice().reverse()){
      const item=document.createElement("div");item.className="item";
      const select=document.createElement("button");select.className="select";
      select.setAttribute("aria-pressed",String(chosen===i));
      const name=document.createElement("span"),coord=document.createElement("small");
      name.textContent=tab==="data"?t.label:(t.check?tr("test"):tr("fitLabel"))+" · "+fmt(t.value);
      if(tab!=="data")coord.textContent=fmt(t[tab])+" px";
      else if(t.color)coord.textContent=rgb(t.color);
      else coord.textContent=fmt(t.x)+", "+fmt(t.y)+" px";
      const v=PickMath.coordinates(t,s,axes);
      const preview=v?("estimate" in v ? fmt(v.estimate)+" ["+fmt(v.low)+", "+fmt(v.high)+"]" : "X "+fmt(v.x)+" · Y "+fmt(v.y)):"";
      select.append(name,coord);select.title=tr("find")+" · "+name.textContent;
      if(preview){
        const values=document.createElement("small");
        values.textContent=preview+(v.outside?" · "+tr("outside"):"");
        values.className=v.outside?"preview warning":"preview";
        select.append(values);
      }
      select.onclick=()=>{
        if(uncommitted())return;
        chosen=i;dx=w/2-(t.x+.5)*zoom;dy=h/2-(t.y+.5)*zoom;
        list();paint();readout(t);lensAt(t);
      };
      const del=document.createElement("button");del.className="remove";del.textContent="×";
      del.setAttribute("aria-label",tr("remove")+" · "+name.textContent);
      del.onclick=()=>{if(!uncommitted())change(()=>{chosen=null;s.items.splice(i,1);});};
      item.append(select,del);el.append(item);
    }
  }
  function redraw(){
    $("mode").value=s.mode;$("orientation").value=s.orientation;$("baseline").value=s.baseline;
    const data=tab==="data";
    for(const b of all("[data-tab]")){
      b.setAttribute("aria-pressed",String(b.dataset.tab===tab));
      $(b.dataset.tab+"Count").textContent=s.items.filter(t=>t.kind===b.dataset.tab).length;
    }
    $("axis").hidden=data;$("check").hidden=data;
    $("geometry").hidden=!data||!["bar","interval"].includes(s.mode);
    $("base").hidden=s.mode!=="bar";$("ends").hidden=!interval();
    if(!data){$("scale").value=s[tab];$("unit").value=s[tab+"Unit"];}
    $("guide").textContent=tr(!data?"chooseTick":interval()?"chooseEnd":isColor()?"chooseColor":"choosePoint");
    $("fieldTitle").textContent=tr(!data?"tickValue":isColor()?"seriesName":"markName");
    const labels=new Set(s.items.filter(t=>t.kind==="data").map(t=>t.label));
    const prefix=isColor()?"Series ":"P";
    let index=1;
    while(labels.has(prefix+index))index++;
    $("entry").inputMode=data?"text":"decimal";
    $("entry").placeholder=data?prefix+index:"0";
    $("command").textContent="graph-digitizer extract panel.png --type "+s.mode+" --config "+s.mode+".json --out-csv data.csv --verify verify.png --json-out result.json --strict";
    $("xp").max=width-1;$("yp").max=height-1;
    const p=pick[part];$("xp").value=p?.x??"";$("yp").value=p?.y??"";
    fitInfo("x");fitInfo("y");list();paint();readout(p);lensAt(p);
    pendingUI();message(tr(p?"press":"empty"));
    $("download").title=errorHint()||tr("exportJob");
  }
  function translate(){
    document.documentElement.lang=en?"en":"zh-CN";
    document.title=tr("station")+" · "+src.name;
    $("language").textContent=en?"中文":"EN";
    all("[data-text]").forEach(el=>el.textContent=tr(el.dataset.text));
    all("[data-hint]").forEach(el=>{
      el.title=tr(el.dataset.hint);el.setAttribute("aria-label",el.title);
    });
    redraw();
  }
  function add(){
    if(!pick.center)return message(tr("offImage"),true);
    const t={...pick.center,kind:tab},entry=$("entry").value.trim();
    if(tab==="data"){
      t.label=entry||$("entry").placeholder;
      if(interval()){
        const a=s.orientation==="horizontal"?"x":"y";
        if(pick.start)t.start=pick.start[a];
        if(pick.end)t.end=pick.end[a];
      }else if(isColor()){
        t.color=lensAt(pick.center);
        if(s.items.some(i=>i.kind==="data"&&i.label===t.label))return message(tr("duplicateSeries"),true);
      }
    }else{
      t.value=PickMath.parse(entry);t.check=$("held").checked;
      const f=PickMath.fit([...s.items,t],tab,s[tab]);
      if(f.error && f.error!=="needTicks"){
        return message(tr(f.error)+(f.residual!=null?" · "+fmt(f.residual)+" px":""),true);
      }
    }
    const problem=PickMath.problem(t,s.mode,s.orientation,src.image_size);
    if(problem)return message(tr(problem),true);
    change(()=>{s.items.push(t);cancel();});
    readout(t);
  }
  all("[data-tab]").forEach(b=>b.onclick=()=>{
    if(b.dataset.tab===tab||uncommitted())return;
    cancel();tab=b.dataset.tab;redraw();
  });
  all("[data-part]").forEach(b=>b.onclick=()=>{
    const k=b.dataset.part;
    if(k!=="center"&&!pick.center)return message(tr("chooseEnd"),true);
    if(k===part&&k!=="center"&&pick[k])delete pick[k];
    part=k;redraw();
  });
  function exact(){
    const x=PickMath.parse($("xp").value),y=PickMath.parse($("yp").value);
    if(!Number.isFinite(x)||!Number.isFinite(y)||x<0||x>=width||y<0||y>=height){
      delete pick[part];paint();pendingUI();message(tr("offImage"),true);return;
    }
    locate({x,y},false);
  }
  $("xp").oninput=exact;$("yp").oninput=exact;
  $("entry").oninput=()=>{
    pendingUI();
    const invalid=tab!=="data"&&$("entry").value.trim()&&!Number.isFinite(PickMath.parse($("entry").value));
    message(tr(invalid?"badNumber":"press"),!!invalid);
  };
  $("entry").onkeydown=e=>{if(e.key==="Enter"&&!e.isComposing){e.preventDefault();add();}};
  $("add").onclick=add;
  $("dismiss").onclick=()=>{cancel();redraw();};
  $("undo").onclick=()=>travel(past,future);
  $("redo").onclick=()=>travel(future,past);
  $("language").onclick=()=>{en=1-en;translate();};
  $("scale").onchange=e=>change(()=>{s[tab]=e.target.value;});
  $("unit").oninput=e=>{s[tab+"Unit"]=e.target.value;dirty=true;};
  $("baseline").oninput=e=>{s.baseline=e.target.value;dirty=true;};
  function chooseMode(key){
    const v=$(key).value;
    const hasData=s.items.some(t=>t.kind==="data");
    if(uncommitted()||(hasData && !confirm(tr("changeMode")))){$(key).value=s[key];return;}
    change(()=>{
      s[key]=v;s.items=s.items.filter(t=>t.kind!=="data");
      if(key==="mode")s.orientation=v==="bar"?"vertical":"horizontal";
      cancel();
    });
  }
  $("mode").onchange=()=>chooseMode("mode");$("orientation").onchange=()=>chooseMode("orientation");
  window.addEventListener("keydown",e=>{
    if(e.key==="Escape"){cancel();redraw();return;}
    if(e.target.matches("input,textarea,select")||e.isComposing)return;
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="z"){
      e.preventDefault();if(e.shiftKey)travel(future,past);else travel(past,future);
    }
  });

  function download(name,obj){
    const a=document.createElement("a");
    const url=URL.createObjectURL(new Blob([JSON.stringify(obj,null,2)+"\n"],{type:"application/json;charset=utf-8"}));
    a.download=name;a.href=url;document.body.append(a);a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(url),5000);
  }
  $("save").onclick=()=>{
    if(uncommitted())return;
    download("picks-"+src.rgb_sha256.slice(0,10)+".json",{format:1,image_size:src.image_size,rgb_sha256:src.rgb_sha256,state:s});
    dirty=false;toast(tr("saved"));
  };
  $("restore").onclick=()=>$("restoreFile").click();
  $("restoreFile").onchange=async e=>{
    const file=e.target.files[0];if(!file)return;e.target.value="";
    try{
      const draft=JSON.parse((await file.text()).replace(/^\uFEFF/,""));
      if(draft.format!==1||draft.rgb_sha256!==src.rgb_sha256||JSON.stringify(draft.image_size)!==JSON.stringify(src.image_size)
          ||!PickMath.validState(draft.state,src))throw Error();
      if((dirty||pending())&&!confirm(tr("replace")))return;
      remember();s=draft.state;dirty=false;cancel();
      tab=["x","y"].find(a=>fitAxis(a).error)||"data";
      redraw();toast(tr("loaded"));
    }catch{toast(tr("invalid"));}
  };
  $("download").onclick=()=>{
    if(uncommitted())return;
    const problem=errorHint();
    if(problem){message(problem,true);toast(problem);return;}
    download(s.mode+".json",PickMath.job(s,src));toast(tr("exported"));
  };
  window.addEventListener("beforeunload",e=>{
    if(dirty||pending()){e.preventDefault();e.returnValue=tr("unsaved");}
  });
  $("filename").textContent=src.name;$("version").textContent="v"+src.version;
  $("dimensions").textContent=width+" × "+height+" px";
  function start(){
    if(img.naturalWidth!==width||img.naturalHeight!==height){toast(tr("failed"));return;}
    ready=true;fit();redraw();
  }
  translate();
  new ResizeObserver(()=>fit(true)).observe($("stage"));
  if(img.complete)start();else{img.onload=start;img.onerror=()=>toast(tr("failed"));}
})();
