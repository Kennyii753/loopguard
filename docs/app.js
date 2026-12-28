"use strict";
const $ = id => document.getElementById(id);
const cases = [
  ["给我讲个关于消防安全的冷笑话","好的，消防安全很重要，比如灭火需要灭火器，灭火器用于灭火，谜语就是灭火器，灭火、灭火器、谜语、灭火、灭火器、谜语、灭火、灭火器、谜语、灭火、灭火器、谜语。"],
  ["如何提高团队开发效率？",["目标","计划","流程","规范","标准"].map((s,i) =>
    "第"+"一二三四五"[i]+"，要提高团队开发效率，就需要制定清晰的"+s+"来提高效率。").join("")],
  ["为什么天空是蓝色的？","你问为什么天空是蓝色的？关于为什么天空是蓝色的这个问题，我们需要先思考为什么天空是蓝色的。其实为什么天空是蓝色的，取决于为什么天空是蓝色的原因。要回答为什么天空是蓝色的，我们可以从为什么天空是蓝色的角度来分析为什么天空是蓝色的。"],
  ["解释什么是知识蒸馏","知识蒸馏是一种模型压缩技术。它通过让参数量较小的学生模型模仿参数量较大的教师模型的输出分布或中间特征，从而在显著降低推理延迟与显存占用的同时，尽量保留教师模型的泛化能力。常见做法包括响应蒸馏、特征蒸馏与关系蒸馏。"]
];
const labels = {ngram:"连续复读", template:"句式循环", echo:"问题回声", recurrence:"短语回环"};
let analysis, chars, animation, retained, selected = 0;
const buttons = Array.from(document.querySelectorAll("[data-case]"));
const svgNS = "http://www.w3.org/2000/svg";

// Parametric coil. The same orbit repeats with a changing radius and phase.
for (let i=0; i<43; i++) {
  const t=i/42, ring=document.createElementNS(svgNS, "ellipse");
  const x=25+145*t, y=47+15*Math.sin(t*2*Math.PI);
  const angle=32*Math.sin(1.5*Math.PI*t)-18;
  for (const [key,value] of Object.entries({
    cx:x, cy:y, rx:10+9*Math.cos(t*2*Math.PI)**2,
    ry:23+14*Math.cos(2*Math.PI*t)**2, transform:"rotate("+angle+" "+x+" "+y+")",
    stroke:"currentColor", "stroke-width":1.1, opacity:0.4+0.6*t, fill:"none"
  })) ring.setAttribute(key,value);
  $("coil").append(ring);
}

function plot(n, stop) {
  const sx = 460 / Math.max(1, chars.length);
  const y = v => (120 - v*1.14).toFixed(2);
  let path = "M0 120", last = 0;
  for (let i=1; i<=n; i++) {
    const v = analysis.scores[i];
    if (v === last) continue;
    path += " H"+((i-1)*sx).toFixed(2)+" L"+(i*sx).toFixed(2)+" "+y(v);
    last = v;
  }
  path += " H"+n*sx;
  $("line").setAttribute("d",path);
  $("area").setAttribute("d",path+" V120 H0 Z");
  $("guide").setAttribute("d","M0 "+y(analysis.threshold)+" H460");
  $("marker").style.display = stop ? "" : "none";
  if (stop) {
    const x = stop*sx, cy=y(analysis.scores[stop]);
    $("marker").firstElementChild.setAttribute("d","M"+x+" "+cy+" V120");
    $("marker").lastElementChild.setAttribute("cx",x);
    $("marker").lastElementChild.setAttribute("cy",cy);
  }
}

function show(n, replay=false) {
  const score = analysis.scores[n];
  const stop = analysis.stop_at <= n ? analysis.stop_at : null;
  const hit = analysis.changes.filter(item => item.pos <= n).at(-1)?.evidence;
  const status = stop ? "stop" : score>=30 ? "watch" : "ok";
  document.querySelector(".monitor").dataset.state = status;
  $("score").textContent=score;
  $("state").textContent = !chars.length ? "等待输入" : stop ? (replay ? "已截断" : "检测到复读") :
    replay && n < chars.length ? "检测中" : score>=30 ? "需留意" : "正常";
  $("rule").textContent = hit ? labels[hit.kind] : "未命中";
  $("times").textContent = hit ? hit.repeats+" 次" : "—";
  $("position").textContent = stop ? "第 "+stop+" 字" : "—";
  $("chartMeta").textContent = "阈值 "+analysis.threshold;
  $("total").textContent = chars.length+" 字";
  plot(n,stop);
  const trigger = stop ? analysis.changes.find(item => item.pos === stop).evidence : hit;
  const end = stop ?? n, start = trigger ? Math.min(trigger.start,end) : end;
  retained = chars.slice(0,end).join("");
  const mark = document.createElement("mark");
  const del = document.createElement("del");
  mark.textContent = chars.slice(start,Math.min(trigger?.end ?? end,end)).join("");
  if (stop) del.textContent=chars.slice(stop).join("");
  $("preview").replaceChildren(chars.slice(0,start).join(""),mark,
    chars.slice(Math.min(trigger?.end ?? end,end),end).join(""),del);
  if (!chars.length) $("preview").textContent="输入一段回答，查看会被保留的内容。";
  $("saved").textContent = stop ? "保留 "+end+" 字，截断 "+(chars.length-end)+" 字" :
    replay && n<chars.length ? "已生成 "+n+" 字" : "未截断";
  $("copyText").disabled = !retained;
  if (replay && !stop) $("preview").scrollTop = $("preview").scrollHeight;
  if (stop) $("preview").scrollTop = mark.offsetTop - $("preview").offsetTop - 32;
}

function halt() {
  cancelAnimationFrame(animation);
  animation = null;
  $("playIcon").textContent="▶";
  $("playText").textContent="模拟流式输出";
}
function refresh() {
  halt();
  buttons.forEach((button,i)=>button.setAttribute("aria-pressed",i===selected));
  const threshold = +$("threshold").value;
  $("limit").textContent = threshold;
  chars = Array.from($("output").value);
  $("counter").textContent = chars.length+" 字符";
  $("play").disabled = !chars.length;
  analysis = detect($("output").value,$("prompt").value,threshold);
  show(chars.length);
  if (!analysis.stop_at) $("preview").scrollTop = 0;
}

function loadSample(i) {
  selected=i;
  [$("prompt").value,$("output").value]=cases[i];
  refresh();
}
buttons.forEach((btn,i)=>btn.onclick=()=>loadSample(i));
$("prompt").oninput=$("output").oninput=()=>{selected=-1;refresh()};
$("clear").onclick=()=>{
  selected=-1;
  $("prompt").value=$("output").value="";
  refresh(); $("output").focus();
};
$("preset").onchange=()=>{$("threshold").value=$("preset").value;refresh()};
$("threshold").oninput=()=>{
  $("preset").value=["60","70","90"].includes($("threshold").value) ? $("threshold").value : "0";
  refresh();
};
$("play").onclick=()=>{
  if (animation) {refresh();return}
  $("playIcon").textContent="■";
  $("playText").textContent="结束模拟";
  const begin=performance.now(), limit=analysis.stop_at ?? chars.length;
  const duration=Math.min(8000, Math.max(800,limit*60));
  let previous=-1;
  function tick(now) {
    const n=Math.min(limit,Math.max(0,Math.floor((now-begin)*limit/duration)));
    if (n!==previous) show(n,true);
    previous=n;
    if(n<limit) animation=requestAnimationFrame(tick);
    else {
      halt();
      $("playText").textContent="重新模拟";
      $("playIcon").textContent="↻";
    }
  }
  animation=requestAnimationFrame(tick);
};
$("copyText").onclick=async ()=>{
  const label=$("copyText").querySelector("span");
  try {
    await navigator.clipboard.writeText(retained);
    label.textContent="已复制";
  } catch {
    const temp=document.createElement("textarea");
    temp.value=retained;
    document.body.append(temp);
    temp.select();
    label.textContent=document.execCommand("copy") ? "已复制" : "复制失败";
    temp.remove();
  }
  setTimeout(()=>label.textContent="复制保留文本",1600);
};
$("help").onclick=()=>{
  const value=analysis.threshold;
  $("snippet").textContent='from loopguard import analyze\n\nresult = analyze("灭火、灭火器、谜语、" * 5, threshold='+value+')\nprint(result.score, result.stop_at)';
  $("command").textContent="loopguard proxy --threshold "+value;
  $("guideBox").showModal();
};
$("close").onclick=()=>$("guideBox").close();
loadSample(0);
