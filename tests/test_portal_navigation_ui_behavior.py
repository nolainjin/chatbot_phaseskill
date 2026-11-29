"""Synthetic navigation regressions, without DB or browser credentials."""
import json
from pathlib import Path
import subprocess

SCRIPT = (Path(__file__).resolve().parents[1] / "static/portal/app.js").read_text()


def run(source, assertions, setup=""):
    code = """
const vm = require('node:vm');
function node(tag='', text='', className='') {
 return {tag,text,className,dataset:{},attributes:{},children:[],hidden:false,
  append(...items){this.children.push(...items)},
  prepend(...items){this.children.unshift(...items)},
  replaceChildren(...items){this.children=items},
  setAttribute(k,v){this.attributes[k]=v},
  focus(options){this.focused=options||true}};
}
const nodes = new Proxy({}, {get:(obj,id)=>obj[id]||(obj[id]=node())});
const c = {console,Date,Error,encodeURIComponent,document:{createElement:node},
 $:id=>nodes[id],el:node,button:(label,action)=>Object.assign(node('button',label),{action}),
 window:{scrollX:0,scrollY:840,scrollTo(x,y){this.restored={x,y}}},
 mobileLayout:{matches:true},contextVersion:0,listVersion:0,reportVersion:0,
 selected:null,reportOpen:false,listPosition:null,csrf:'synthetic',org:'a',
 query:()=>'?org_id=a',has:()=>false,returnToCases(){},
 intakeStatus:x=>x,reviewStatus:x=>x,evidenceStatus:x=>x,
 syncCaseView(){},notice(){},clearWorkspace(){c.cleared=true;c.contextVersion++},
 clearInstitutionContext(){c.denied=true;c.contextVersion++}};
vm.createContext(c);
SETUP
vm.runInContext(SOURCE,c);
(async()=>{ ASSERTIONS })().catch(e=>{console.error(e);process.exitCode=1});
""".replace("SOURCE", json.dumps(source)).replace("SETUP", setup).replace("ASSERTIONS", assertions)
    result = subprocess.run(["node", "-e", code], check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def test_return_restores_same_selected_node_and_scroll_without_refetch():
    source = SCRIPT[SCRIPT.index("function syncCaseView()"):SCRIPT.index('mobileLayout.addEventListener')]
    result = run(source, """
const selected=node('button');selected.dataset.caseId='18';
nodes.cases.children=[selected];c.selected='18';c.reportOpen=true;c.listPosition={x:0,y:840};
c.returnToCases();
console.log(JSON.stringify({selected:c.selected,focus:selected.focused,
 listHidden:nodes['case-list'].hidden,reportHidden:nodes.report.hidden,
 restored:c.window.restored,rows:nodes.cases.children.length}));
""")
    assert result == {"selected": "18", "focus": {"preventScroll": True},
                      "listHidden": False, "reportHidden": True,
                      "restored": {"x": 0, "y": 840}, "rows": 1}


def test_latest_report_wins_when_responses_arrive_out_of_order():
    source = SCRIPT[SCRIPT.index("async function showReport("):SCRIPT.index('$("google-login").onclick')]
    result = run(source, """
const responses={};c.api=path=>new Promise(resolve=>responses[path]=resolve);
const a=c.showReport('1'),b=c.showReport('2');
const report=id=>({management_id:'TEST-'+id,status:'complete',updated_at:'2026-11-05',
 version:1,summary:{slots:{}},slot_labels:{},sources:{},reviews:[]});
responses['/intakes/2?org_id=a'](report('2'));await b;
responses['/intakes/1?org_id=a'](report('1'));await a;
console.log(JSON.stringify({selected:c.selected,heading:nodes.report.children[1].text,
 reportOpen:c.reportOpen,position:c.listPosition}));
""")
    assert result == {"selected": "2", "heading": "TEST-2 접수 보고서",
                      "reportOpen": True, "position": {"x": 0, "y": 840}}


def test_late_api_result_cannot_restore_previous_context():
    source = SCRIPT[SCRIPT.index("async function api("):SCRIPT.index("function clearWorkspace()")]
    result = run(source, """
let resolve;c.fetch=()=>new Promise(r=>resolve=r);
const pending=c.api('/intakes/26?org_id=a').catch(e=>e.message);
c.contextVersion++;
resolve({ok:true,json:async()=>({management_id:'TEST-26'})});
console.log(JSON.stringify({result:await pending,cleared:!!c.cleared}));
""")
    assert result == {"result": "stale-context", "cleared": False}


def test_context_reset_discards_report_selection_and_return_position():
    source = SCRIPT[SCRIPT.index("function syncCaseView()"):SCRIPT.index('mobileLayout.addEventListener')]
    result = run(source, """
c.selected='18';c.reportOpen=true;c.listPosition={x:0,y:840};
nodes.report.append(node('p','SYNTHETIC BODY'));
c.resetCaseView();
console.log(JSON.stringify({selected:c.selected,position:c.listPosition,reportOpen:c.reportOpen,
 report:nodes.report.children.map(x=>x.text),reportHidden:nodes.report.hidden,
 version:c.reportVersion}));
""")
    assert result == {"selected": None, "position": None, "reportOpen": False,
                      "report": ["접수 보고서"], "reportHidden": True, "version": 1}


def test_late_list_cannot_replace_newer_search_results():
    source = SCRIPT[SCRIPT.index("async function list()"):SCRIPT.index("async function showReport(")]
    result = run(source, """
const responses=[];c.offset=0;c.api=()=>new Promise(resolve=>responses.push(resolve));
nodes.search.value='';const first=c.list();
nodes.search.value='TEST-18';const filtered=c.list();
const item=id=>({id,management_id:'TEST-'+id,status:'complete',updated_at:'2026-11-05'});
responses[1]({items:[item('18')]});await filtered;
responses[0]({items:[item('1'),item('2')]});await first;
console.log(JSON.stringify({ids:nodes.cases.children.map(x=>x.dataset.caseId),
 status:nodes['search-status'].textContent,prev:nodes.prev.disabled,next:nodes.next.disabled}));
""")
    assert result == {"ids": ["18"], "status": "관리번호 ‘TEST-18’ 검색 결과",
                      "prev": True, "next": True}


def test_search_status_clears_when_returning_to_unfiltered_list():
    source = SCRIPT[SCRIPT.index("async function list()"):SCRIPT.index("async function showReport(")]
    result = run(source, """
c.offset=0;c.api=async()=>({items:[]});
nodes.search.value='TEST-18';await c.list();
await nodes.cases.children[1].action();
console.log(JSON.stringify(nodes['search-status'].textContent));
""", setup="c.resetCaseView=()=>{};")
    assert result == ""


def test_logout_success_is_not_discarded_when_institution_changes():
    source = SCRIPT[SCRIPT.index("async function api("):SCRIPT.index("function clearWorkspace()")]
    result = run(source, """
let resolve;c.fetch=()=>new Promise(r=>resolve=r);
const pending=c.api('/auth/logout','POST',{});
c.contextVersion++;
resolve({ok:true,json:async()=>({logged_out:true})});
console.log(JSON.stringify(await pending));
""")
    assert result == {"logged_out": True}


def test_unconfirmed_report_field_never_displays_a_stale_answer():
    source = SCRIPT[SCRIPT.index("async function showReport("):SCRIPT.index('$("google-login").onclick')]
    result = run(source, """
c.has=()=>true;
c.api=async()=>({management_id:'TEST-QUALITY',status:'complete',updated_at:'2026-11-05',
 version:9,summary:{slots:{expectation:'저녁에 책상에 앉으면요',symptom_context:'저녁에 책상에 앉으면요'},
 slot_evidence:{expectation:{status:'unconfirmed',value:'오래된 잘못된 값'}},
 report_quality:{repairs:[{field:'expectation'}]}},
 slot_labels:{expectation:'상담 기대',symptom_context:'증상 시기·일상 영향'},
 sources:{symptom_context:[{day:'2026-11-05',seq:6},{day:'2026-11-05',seq:12}]},reviews:[]});
await c.showReport('1');
const walk=n=>[n,...n.children.flatMap(walk)];
const field=walk(nodes.report).find(n=>n.className==='field' && walk(n).some(child=>child.text==='상담 기대'));
const all=walk(nodes.report).map(n=>n.text);
console.log(JSON.stringify({expectation:walk(field).map(n=>n.text).filter(Boolean),
 staleValueVisible:all.includes('오래된 잘못된 값'),
 timingOccurrences:all.filter(t=>t==='저녁에 책상에 앉으면요').length,
 repairNotices:all.filter(t=>t?.includes('미확인 항목은 상담사가 직접 확인')).length,
 sources:all.filter(t=>t?.startsWith('출처 #'))}));
""")
    assert result == {"expectation": ["상담 기대", "미확인"],
                      "staleValueVisible": False, "timingOccurrences": 1,
                      "repairNotices": 1, "sources": ["출처 #6", "출처 #12"]}


def test_report_field_headers_sources_review_row_and_saved_time():
    statuses = SCRIPT[SCRIPT.index("const intakeStatus"):SCRIPT.index("const portalTitle")]
    report = SCRIPT[SCRIPT.index("async function showReport("):SCRIPT.index('$("google-login").onclick')]
    result = run(statuses + report, """
const statuses=['answered','confirmed','unconfirmed','unclear','declined','not_applicable'];
const entries=fn=>Object.fromEntries(statuses.map(status=>[status,fn(status)]));
const updated='2026-11-05T00:00:00Z';
const data={management_id:'TEST-18',status:'complete',updated_at:updated,version:42,
 review_status:'unreviewed',reviews:[{actor_id:'tester',status:'needs_followup',created_at:updated}],
 summary:{slot_evidence:entries(status=>({status,value:'값'})),
 center_requests:[{label:'요청',text:'요청 내용',status:'unclear'}]},
 slot_labels:entries(status=>status),
 sources:{answered:[{seq:2},{seq:3}],'center_request:0':[{seq:4}]}};
c.api=async()=>data;c.has=()=>true;await c.showReport('18');
const walk=n=>[n,...n.children.flatMap(walk)];
const all=walk(nodes.report);
const fields=Object.fromEntries(all.filter(n=>n.className==='field').map(n=>{
 const [head,value]=n.children;
 return [head.children[0].text,{head:head.className,first:head.children[0].tag,
  chips:walk(head).filter(i=>i.className==='field-state').map(i=>i.text),
  sources:walk(head).filter(i=>i.tag==='button').map(i=>i.text),valueTag:value.tag}];
}));
const review=nodes.report.children.find(n=>n.children[0]?.text==='상담사 검토 상태');
const meta=all.find(n=>n.className==='report-meta').children.map(n=>n.text);
console.log(JSON.stringify({fields,review:review.children.map(n=>n.text),
 actions:review.children[1].children.map(n=>[n.tag,n.text]),
 saved:meta.filter(text=>text.startsWith('저장 시각')),timestamp:new Date(updated).toLocaleString()}));
""")
    fields = result["fields"]
    assert all((f["head"], f["first"], f["valueTag"]) == ("field-header", "strong", "p") for f in fields.values())
    assert {key: field["chips"] for key, field in fields.items()} == {
        "answered": [], "confirmed": [], "unconfirmed": [], "unclear": ["추가 확인 필요"],
        "declined": ["답변하지 않음"], "not_applicable": ["해당 없음"], "요청": ["추가 확인 필요"],
    }
    assert fields["answered"]["sources"] == ["출처 #2", "출처 #3"]
    assert fields["요청"]["sources"] == ["원문 출처 #4"]
    assert result["saved"] == [f"저장 시각: {result['timestamp']}"]
    assert result["actions"] == [["span", "상담사 미확인"], ["button", "담당자 확인 완료"], ["button", "추가 확인 필요"]]
    assert result["review"] == ["상담사 검토 상태", "", f"tester · 추가 확인 필요 · {result['timestamp']}"]


def test_unchanged_report_has_no_repair_notice():
    source = SCRIPT[SCRIPT.index("async function showReport("):SCRIPT.index('$("google-login").onclick')]
    result = run(source, """
c.api=async()=>({management_id:'TEST-VALID',status:'complete',updated_at:'2026-11-05',
 version:1,summary:{slots:{expectation:'걱정을 다루는 방법을 배우고 싶어요'}},
 slot_labels:{expectation:'상담 기대'},sources:{},reviews:[]});
await c.showReport('1');
const walk=n=>[n,...n.children.flatMap(walk)];
console.log(JSON.stringify({notices:walk(nodes.report).filter(n=>n.text?.includes('미확인 항목은 상담사가 직접 확인')).length,
 preserved:walk(nodes.report).some(n=>n.text==='걱정을 다루는 방법을 배우고 싶어요')}));
""")
    assert result == {"notices": 0, "preserved": True}


def test_crisis_report_reasons_quotations_and_raw_boundary():
    source = SCRIPT[SCRIPT.index("async function showReport("):SCRIPT.index('$("google-login").onclick')]
    result = run(source, """
c.has=p=>p==='raw:read';
const data={management_id:'TEST-C',status:'in_progress',updated_at:'2026-11-05',version:2,
 summary:{crisis_detected:true,crisis_reasons:['signal','track','red_flag'],crisis_notes:[{text:'합성 문장'}],
 track:'위기',red_flags:['crisis_plan_means']},slot_labels:{},sources:{'crisis:0':[{seq:3}]},reviews:[]};
c.api=async()=>data;
async function boxText(){await c.showReport('c');const box=nodes.report.children.find(n=>n.children[0]?.text==='위기 표현');
 const walk=n=>[n.text,...n.children.flatMap(walk)];return walk(box);}
const active=await boxText();c.has=()=>false;const noRaw=await boxText();
data.raw_expired=true;c.has=()=>true;const expired=await boxText();
data.summary.crisis_reasons=['safety','track'];const safety=await boxText();
delete data.summary.crisis_reasons;data.summary.crisis_signal_detected=true;const legacy=await boxText();
delete data.summary.track;delete data.summary.red_flags;const flagOnly=await boxText();
console.log(JSON.stringify({active,noRaw,expired,safety,legacy,flagOnly}));
""")
    labels = {"대화 중 위기 표현 감지", "가정·대인 안전 우려 표현", "트랙 위기", "계획·수단 칸 응답"}
    shown = lambda texts: [text for text in texts if text in labels]
    assert shown(result["active"]) == ["대화 중 위기 표현 감지", "트랙 위기", "계획·수단 칸 응답"]
    assert "합성 문장" in result["active"] and "출처 #3" in result["active"]
    assert "합성 문장" not in result["noRaw"] and "출처 #3" not in result["noRaw"]
    assert "위기 표현" in result["expired"] and "합성 문장" not in result["expired"]
    assert shown(result["safety"]) == ["가정·대인 안전 우려 표현", "트랙 위기"]
    assert shown(result["legacy"]) == ["트랙 위기", "계획·수단 칸 응답"]
    assert all("위기 표현 감지" not in text for text in result["legacy"] + result["flagOnly"])
    assert result["flagOnly"][-1] == "대화 중 자해·자살·타해나 안전을 위협받는다는 표현이 규칙이나 AI 판단에 걸리면 표시합니다. 위험 정도를 판단한 것이 아니니 직접 확인해 주세요."


def run_update_screen(assertions):
    # Execute the production API, institution switch, refresh, logout and timers.
    source = (SCRIPT[SCRIPT.index("async function api("):SCRIPT.index("const emailMode")]
              + SCRIPT[SCRIPT.index("const portalTitle"):SCRIPT.index("async function load()")]
              + SCRIPT[SCRIPT.index("function clearInstitutionContext()"):SCRIPT.index("function configureTestbed")]
              + SCRIPT[SCRIPT.index("async function selectOrg()"):SCRIPT.index("async function showReport(")]
              + SCRIPT[SCRIPT.index("async function logout()"):SCRIPT.index('$("logout").onclick')])
    setup = """
const assert=require('node:assert/strict'), tasks=new Map(), listeners={}, memory=new Map(), tones=[];
let serial=0, feed={complete:['old'],crisis:[]};
let rows=[{id:'c',management_id:'TEST-C',crisis:true,crisis_needs_review:true,review_status:'reviewed'}];
const requests=[];
c.AbortController=AbortController;
c.document.title='기관 포털';c.document.addEventListener=(name,fn)=>listeners[name]=fn;
c.localStorage={getItem:k=>memory.get(k),setItem:(k,v)=>memory.set(k,v)};
c.setTimeout=(fn,ms)=>{tasks.set(++serial,{fn,ms});return serial};c.clearTimeout=id=>tasks.delete(id);
c.window.AudioContext=class {state='running';currentTime=0;
 createOscillator(){return {frequency:{setValueAtTime:v=>tones.push(v)},connect(){},start(){},stop(){}}}
 createGain(){return {gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){}}}};
c.work=fn=>fn();c.resetCaseView=()=>{};c.loadDevices=async()=>{};
c.has=p=>c.permissions.includes(p);c.query=()=>'?org_id='+c.org;
nodes.search.value='';
const choose=id=>{nodes.org.value=id;nodes.org.selectedOptions=[{dataset:{permissions:'["report:read"]'}}];};
const response=(body,status=200)=>({ok:status===200,status,json:async()=>body});
c.fetch=async (path,options)=>{
 if(path.includes('/intakes/updates')){requests.push(path);return typeof feed==='function'?feed(options.signal):response(feed);}
 if(path.includes('/summary'))return response({total:1,complete:0,unreviewed:1,crisis_unreviewed:1});
 if(path.includes('/intakes?')){
   const search=new URL('https://synthetic.invalid'+path).searchParams.get('search');
   return response({items:rows.filter(row=>row.management_id.includes(search))});
 }
 return response({});
};
const settle=()=>new Promise(resolve=>setImmediate(resolve));
async function tick(ms=30000){
 const matches=[...tasks].filter(([,task])=>task.ms===ms);assert.equal(matches.length,1);
 const [id,task]=matches[0];
 tasks.delete(id);await task.fn();
}
const title=()=>c.document.title, msg=()=>nodes['update-message'].textContent;
"""
    return run(source, assertions + '\nconsole.log(JSON.stringify(true));', setup)


def test_poll_baseline_union_sound_and_refresh():
    assert run_update_screen("""
choose('A');await c.selectOrg();await settle();
assert.equal(title(),'기관 포털');assert.equal(nodes['update-actions'].hidden,true);
assert.equal(nodes.cases.children[0].className,'case crisis-unreviewed');
assert.ok(nodes.cases.children[0].children[2].children.some(n=>n.text==='위기 표현'));
assert.equal(nodes['sound-toggle'].attributes['aria-pressed'],'false');
feed={complete:['done','old'],crisis:[]};await tick();
assert.equal(msg(),'새로 전달된 접수 1건');assert.equal(title(),'(1) 기관 포털');
assert.equal(nodes['update-message'].attributes.role,'status');assert.deepEqual(tones,[]);
nodes['sound-toggle'].onclick();listeners.click();assert.deepEqual([...memory.values()],['on']);
feed={complete:['both','done','old'],crisis:['ongoing','both']};await tick();
assert.equal(msg(),'새로 전달된 접수 1건\\n위기 표현이 나온 접수 2건 — 대화가 아직 끝나지 않았을 수 있어요');
assert.equal(title(),'(3) 기관 포털');assert.equal(nodes['update-message'].attributes.role,'alert');
assert.deepEqual(tones,[740,920]);
rows=['both','done','ongoing'].map(id=>({id,management_id:id}));
await nodes['update-refresh'].onclick();
assert.equal(title(),'기관 포털');assert.equal(msg(),'');assert.ok(nodes['update-actions'].hidden);
await tick();assert.equal(msg(),'');assert.deepEqual(tones,[740,920]);
feed={complete:['new','both','done','old'],crisis:['ongoing','both']};await tick();
assert.equal(title(),'(1) 기관 포털');assert.equal(tones.at(-1),520);
nodes['update-dismiss'].onclick();assert.equal(title(),'기관 포털');
await c.logout();assert.equal(tasks.size,0);assert.ok(nodes['sound-toggle'].hidden);
""")


def test_search_refresh_keeps_unrendered_alerts_and_test_counts():
    assert run_update_screen("""
choose('A');await c.selectOrg();await settle();
feed={complete:['a','b','old'],crisis:['a','c'],test:['a','b']};await tick();
assert.equal(msg(),'새로 전달된 접수 1건 (시험 1건 포함)\\n위기 표현이 나온 접수 2건 (시험 1건 포함) — 대화가 아직 끝나지 않았을 수 있어요');
rows=[{id:'a',management_id:'TEST-ALPHA'},{id:'b',management_id:'TRY-BETA'}];
nodes.search.value='ALPHA';await c.refresh();
assert.ok(nodes.cases.children.length===1 && nodes.cases.children[0].dataset.caseId==='a');
assert.equal(msg(),'새로 전달된 접수 1건 (시험 1건 포함)\\n위기 표현이 나온 접수 1건 — 대화가 아직 끝나지 않았을 수 있어요');
await nodes['update-refresh'].onclick();assert.equal(title(),'(1) 기관 포털');
nodes['update-dismiss'].onclick();assert.equal(msg(),'');
""")


def test_poll_timeout_retries_then_regular_interval_and_delay_recovery():
    assert 'id="update-delay" role="status"' in (Path(__file__).resolve().parents[1] / "static/portal/index.html").read_text()
    assert run_update_screen("""
feed=signal=>new Promise((resolve,reject)=>signal.addEventListener('abort',()=>reject(Error('timeout'))));
choose('A');await c.selectOrg();await tick(15000);await settle();
feed=()=>response({},429);await tick(5000);
feed=()=>{throw Error('offline')};await tick(5000);await tick(5000);
assert.equal(requests.length,4);
assert.ok(requests[0].endsWith('&initial=1') && requests.slice(1).every(path=>!path.includes('initial=')));
feed={complete:['baseline'],crisis:[],test:[]};await tick();assert.equal(msg(),'');
feed=()=>response({},429);await tick();
feed=()=>{throw Error('offline')};await tick();await tick();
assert.equal(nodes['update-delay'].textContent,'');
await tick(120000);assert.match(nodes['update-delay'].textContent,/^새 접수 확인이 늦어지고 있어요 · 마지막 확인 [0-2][0-9]:[0-5][0-9]$/);
feed={complete:['new','baseline'],crisis:[],test:[]};await tick();
assert.equal(nodes['update-delay'].textContent,'');assert.equal(msg(),'새로 전달된 접수 1건');
""")


def test_poll_visibility_context_switch_late_response_and_denials():
    assert run_update_screen("""
choose('A');await c.selectOrg();await settle();
c.document.hidden=true;listeners.visibilitychange();
feed=()=>{throw new Error('offline')};await tick(60000);assert.equal(msg(),'');
let finish,signalA;feed=signal=>{signalA=signal;return new Promise(resolve=>finish=resolve)};
const old=tick(60000);
feed={complete:['b-old'],crisis:['b-risk']};choose('B');await c.selectOrg();await settle();
assert.equal(signalA.aborted,true);finish(response({},403));await old;
assert.equal(c.org,'B');assert.equal(title(),'기관 포털');
c.document.hidden=false;listeners.visibilitychange();
feed={complete:['b-new','b-old'],crisis:['b-risk']};await tick();assert.equal(title(),'(1) 기관 포털');
feed=()=>response({},403);await tick();assert.equal(tasks.size,0);assert.equal(c.org,'');assert.equal(msg(),'');
feed={complete:[],crisis:[]};choose('B');await c.selectOrg();await settle();
feed=()=>response({},401);await tick();assert.equal(tasks.size,0);assert.ok(nodes.workspace.hidden);
""")


def test_remembered_sound_and_unavailable_storage():
    source = SCRIPT[SCRIPT.index("const portalTitle"):SCRIPT.index("async function load()")]
    for available, pressed in [(True, "true"), (False, "false")]:
        setup = "c.document.addEventListener=()=>{};c.localStorage={getItem(){%s}};" % (
            "return 'on'" if available else "throw Error('blocked')")
        assert run(source, "console.log(JSON.stringify(nodes['sound-toggle'].attributes['aria-pressed']));", setup) == pressed
