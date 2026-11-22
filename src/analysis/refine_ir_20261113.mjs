// 기존 IR 초안을 불러와 문구·평가 조건·발표 순서를 정리한다.
import fs from 'node:fs/promises';
import path from 'node:path';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
const ROOT = path.resolve(import.meta.dirname, '../..');
const RUNTIME = 'C:/Users/ddolm/.cache/codex-runtimes/codex-primary-runtime/dependencies';
process.env.RUNTIME_NODE_MODULES = RUNTIME + '/node/node_modules';
const req = createRequire(process.env.RUNTIME_NODE_MODULES + '/runtime.cjs');
const { FileBlob, PresentationFile } = await import(pathToFileURL(req.resolve('@oai/artifact-tool')).href);
const SKILL = 'C:/Users/ddolm/.codex/plugins/cache/openai-primary-runtime/presentations/26.1011.11113/skills/presentations';
const TMP = path.join(ROOT, 'outputs/ir_refine_20261113_private');
const OUT = path.join(ROOT, '문서/발표/IR피치덱_다듬은본_K녹조AX팀_20261113_v4.pptx');
const SOURCE = path.join(ROOT, '문서/발표/IR피치덱_양식채움_K녹조AX팀_20261113.pptx');
await fs.mkdir(TMP + '/final', { recursive: true });
const p = await PresentationFile.importPptx(await FileBlob.load(SOURCE));
const blue = '#176489', ink = '#172C3C', mute = '#536674';
function text(s, value, x, y, w, h, size=29, bold=false, color=ink) {
  const o=s.shapes.add({geometry:'textbox',name: bold?'heading':'body',position:{left:x,top:y,width:w,height:h},fill:'none',line:{fill:'none',width:0}});
  o.text=value; o.text.style={fontFamily:'맑은 고딕',fontSize:size,bold,color}; o.text.insets=0; return o;
}
function base(i,title,subtitle='') {
  const s=p.slides.items[i]; s.shapes.deleteAll();
  for(const im of [...s.images.items]) s.images.deleteById(im.id);
  for(const t of [...s.tables.items]) s.tables.deleteById(t.id);
  s.background.fill='#FFFFFF';
  text(s,title,64,48,1152,90,44,true);
  if(subtitle)text(s,subtitle,64,145,1152,56,25,false,blue);
  text(s,`${i<12?'K-녹조 원스톱 AX':'기술·사업 참고'}   ${String(i+1).padStart(2,'0')}`,64,675,1152,23,16,false,mute);
  return s;
}
function rows(s,items,{y=235,width=1130,size=29,gap=105}={}) {
  items.forEach((v,j)=>text(s,v,64,y+j*gap,width,gap-13,size));
}
function note(s,content,source='') {s.speakerNotes.text=content+'\n\n근거: '+source;}
function table(s,values,{y=224,h=350,widths}={}) {
 const t=s.tables.add({rows:values.length,columns:values[0].length,left:64,top:y,width:1152,height:h,values,columnWidths:widths});
 for(let r=0;r<values.length;r++)for(let c=0;c<values[0].length;c++){
  const cell=t.getCell(r,c);cell.fill=r===0?'#176489':r%2?'#EFF5F8':'#FFFFFF';
  cell.text.style={fontFamily:'맑은 고딕',fontSize:23,bold:r===0,color:r===0?'#FFFFFF':ink};
 }
 return t;
}
const evalSource='문서/분석/규칙식_vs_AI4클래스_24일전체_20260906/summary.md';
const seqSource='src/sequoia/README.md（2026-11-13）';
let s=base(0,'K-녹조 원스톱 AX','드론 녹조 지도를 대응 의사결정에 연결합니다');
text(s,'드론 사진 249장\n지도·경보 산출 7분 22초',64,245,1100,195,60,true,blue);
text(s,'K-녹조AX팀 · 서울시립대학교\n한국수자원공사 사장상 수상',64,510,1100,95,28);
note(s,'안녕하세요. K-녹조AX팀입니다. 저희는 드론 영상을 녹조 지도로 자동 처리하고, 이동 예측과 제거선 배정으로 연결하는 서비스를 개발하고 있습니다. 기존 측정 사례에서 사진 249장의 지도와 경보를 7분 22초에 산출했습니다. 제거선 연계는 가상 환경에서 검증 중입니다.','기존 IR 초안 및 기존 발표 덱 16·26쪽. 7분 22초는 기존 측정 기록이며 이번 편집에서 재측정하지 않음. 촬영 비행시간을 포함한 시간으로 해석하지 않음.');
s=base(1,'분석이 늦어지면 대응 위치도 달라집니다','문제는 촬영 이후의 분석 대기와 출동 판단입니다');
rows(s,['현행 절차는 촬영·외주 분석·결과 확인으로 나뉩니다','분석을 기다리는 동안 수면 녹조는 이동할 수 있습니다','담당자는 최신 분포도와 우선 대응 구역이 필요합니다']);
note(s,'드론으로 촬영해도 분석 결과를 받는 데 시간이 걸립니다. 그사이 녹조 위치가 달라지면 담당자는 과거 지도를 보고 대응하게 됩니다. 저희가 줄이려는 것은 촬영 이후의 분석 대기와, 대응 구역을 정하는 데 필요한 시간입니다.','기존 IR 초안 문제 인식. 외주 8~48시간은 사례 범위와 측정 기준을 확인하기 전 본문 정량 비교에서 제외.');
s=base(2,'드론 사진을 지도와 경보로 자동 처리','249장 처리 사례 · 사람 개입 없이 지도·경보 산출');
text(s,'7분 22초',64,225,1120,135,92,true,blue);
table(s,[['위치 계산','영상 합성','AI 판정','경보'],['51초','4분 42초','1분 32초','17초']],{y:405,h:130});
text(s,'기존 측정 사례입니다. 장수·장비·영상 조건에 따라 처리 시간이 달라집니다',64,578,1152,60,23,false,mute);
note(s,'촬영 사진을 입력하면 위치 계산, 영상 합성, AI 판정, 경보까지 자동으로 처리합니다. 기존 249장 사례의 총 처리 시간은 7분 22초였습니다. 모든 비행에서 같은 시간을 보장하는 수치는 아니며, 기관 실증에서는 장비와 사진 수를 함께 기록해 다시 측정하겠습니다.','기존 발표 덱 16쪽의 시간 분해. 합계 51+282+92+17=442초.');
s=base(3,'지도는 구현, 제거선 연계는 가상 검증','실제 구현 범위와 다음 개발 범위를 구분합니다');
table(s,[['단계','현재 상태'],['촬영 데이터 입력·AI 분포도','구현'],['녹조 이동 예측·임무 배정','가상 환경 구현'],['새 분포도에 따른 보정','가상 환경 구현'],['자율 제거선 수거','개발 예정']],{h:350,widths:[670,482]});
text(s,'기존 가상 운영 기록: 2.5시간, 임무 8건, 접촉 0회',64,600,1152,45,25,false,blue);
note(s,'현재 지도 산출 경로는 구현돼 있습니다. 이동 예측, 임무 배정, 새 지도에 따른 보정은 디지털 트윈에서 구현했습니다. 기존 가상 운영 기록은 2.5시간 동안 임무 8건, 접촉 0회입니다. 실제 제거선 수거와 현장 안전성은 다음 검증 과제입니다.','기존 발표 덱 11·19쪽. 가상 운영 결과를 실제 운항 실적으로 해석하지 않음.');
s=base(4,'스컴 미탐과 그림자 오탐을 줄인 사례','대청호 12일·2,601컷 · 사람 라벨 기준 화소 합산');
table(s,[['평가 항목','기준 규칙식','AI unet-s42'],['스컴 구역 미탐','79.7%','7.1%'],['그림자를 녹조로 오탐','41.7%','2.8%'],['녹조 클래스 IoU','61.8%','69.1%']],{h:290});
text(s,'규칙식 NDCI > −0.03 · AI 기본 판정(argmax)\n스컴은 보고서의 RE/G≥0.15 구역 정의 · 현장 독립 정답 검증과 구분',64,555,1152,90,23,false,mute);
note(s,'처리 속도와 함께 놓치는 구역을 줄이는지도 비교했습니다. 기존 보고서의 12일 2,601컷에서 unet-s42 기본 판정은 규칙식 대비 스컴 미탐과 그림자 오탐이 적었습니다. 다만 사람 라벨 기준의 화소 평가이며, 다른 모델이나 임계값의 성능과 섞지 않았습니다. 현장 독립 정답 검증은 추가로 필요합니다.',evalSource+' heldout12. 스컴 미탐 7.1%는 attunet-s31 수치가 아님. τ=0.90 적용 행은 미탐 18.6%, 그림자 오탐 1.2%. 라벨에 날짜별 NDCI 기준이 포함될 가능성을 고려해야 함.');
s=base(5,'수역 단위 분석·관제 구독을 제안합니다','사업 모델 가설 · 가격과 구매 의사는 기관 실증에서 확인');
rows(s,['고객 후보   K-water와 지자체 수질 담당 부서','제공 가치   반복 촬영 자료의 지도 산출과 시계열 관리','진입 상품   회당 분석으로 시작해 연간 구독을 제안'],{gap:100});
text(s,'제거선 운영 수익은 개발·협력 방식 결정 이후 검토합니다',64,570,1152,58,25,false,blue);
note(s,'사업 모델은 수역 단위 분석·관제 구독을 제안합니다. 먼저 회당 분석으로 실제 업무에 필요한지 확인하고, 반복 촬영과 시계열 관리 수요가 확인되면 구독으로 전환하는 방식입니다. 구독료, 회당 단가, 유료 계약은 아직 확정하지 않았습니다.','기존 IR 구성안 BM 제안. 확정 상품·고객·매출을 뜻하지 않음.');
s=base(6,'국내 수질 관리 기관부터 진입','현재 확보한 데이터와 적용 경험에서 출발합니다');
rows(s,['대청호   기존 데이터와 지도 산출 경로를 활용','강정고령보   다른 수역·카메라로 적용 범위 점검','기관 실증   운영 수역 수와 반복 촬영 수요를 확인']);
text(s,'시장 규모는 구매 가능한 기관·수역과 분석 예산으로 산정할 계획입니다',64,577,1152,62,24,false,blue);
note(s,'초기 진입은 경험이 있는 국내 수역부터 제안합니다. 대청호 데이터로 만든 경로를 강정고령보의 다른 카메라로 넓혀 보는 중입니다. 시장 규모는 전체 녹조 대응 예산을 매출로 간주하지 않고, 실제 구매 주체와 분석 예산을 확인해 산정하겠습니다.','기존 IR 구성안 및 '+seqSource+'. 시장 규모 숫자와 기관 계약은 현재 확인되지 않음.');
s=base(7,'다른 카메라에서도 날짜별 녹조 차이를 포착','강정고령보 · Sequoia 4밴드 · 4회 비행의 탐색 결과');
text(s,'녹조 없는 날\nAI 판정 면적 3%',64,240,365,130,34,true,blue);
text(s,'녹조 날\nAI 판정 면적 80%',64,420,365,130,34,true,blue);
s.images.add({blob:new Uint8Array(await fs.readFile(path.join(ROOT,'data/07_sequoia/analysis/before_after_1002_1015.png'))),contentType:'image/png',fit:'contain',position:{left:440,top:220,width:776,height:380},alt:'10월 2일과 15일의 변환 전후 드론 지도 및 위성 비교'});
text(s,'10/15·10/2 같은 시각 위성과 녹조 유무 방향 일치 · 면적 비율은 정확도와 다릅니다',64,608,1152,48,22,false,mute);
note(s,'다른 수역과 카메라로 넓힌 탐색 결과입니다. 위치 보강과 파장 변환 후, 10월 15일 AI 녹조 판정 면적은 80%, 10월 2일은 3%였습니다. 같은 시각 위성의 녹조 유무와 방향이 맞았습니다. 이는 정확도 80%라는 뜻이 아닙니다. 4회 비행 결과이고 변환 가정과 위치 오차가 남습니다.',seqSource+' 및 data/07_sequoia/analysis/before_after_1002_1015.png. 10/7 두 비행은 다음 날 위성과 비교. 변환식 학습 제외일이 다름.');
s=base(8,'현장 실증으로 유료 전환 조건을 확인','기관·일정·비용 조건은 협의 전인 제안입니다');
rows(s,['실증 협의   대상 수역·촬영 조건·담당 업무를 정합니다','성능 확인   처리 시간·심각 구역 재현율·위치 오차를 측정합니다','도입 판단   반복 사용 의사와 지불 가능 금액을 확인합니다'],{size:28});
note(s,'다음 단계는 기관 실증입니다. 먼저 대상 수역과 업무를 정하고, 처리 시간과 심각 구역 재현율, 위치 오차를 함께 측정하겠습니다. 이후 담당자의 반복 사용 의사와 지불 가능 금액을 확인해 유료 전환을 판단하는 방식입니다. 무료 여부와 기관, 일정은 아직 협의 전입니다.','기존 IR 구성안 POC 제안을 정리. 현재 체결된 POC 또는 구매 계약으로 표현하지 않음.');
s=base(9,'검증 결과에 맞춰 기능과 수역을 확대','개발 로드맵 제안 · 일정과 예산은 협의 후 확정');
table(s,[['단계','완료 조건'],['현재','지도 산출 구현, 타 센서 탐색, 트윈 가상 운영'],['다음 실증','다른 날짜·수역 성능과 현장 위치 정확도 확인'],['제거선 연계','협력 방식 결정, 안전 기준과 시범 운항 검증'],['사업 확대','유료 전환과 반복 도입 확인 후 적용 수역 확대']],{h:355,widths:[270,882]});
note(s,'확대 계획은 검증 결과와 연결했습니다. 우선 다른 날짜와 수역에서도 성능이 유지되는지, 위치가 현장 대응에 충분한지 확인해야 합니다. 제거선은 협력 방식과 안전 기준을 정한 뒤 시범 운항으로 넘어갑니다. 이후 유료 도입과 반복 사용이 확인되면 수역을 확대하겠습니다.','기존 IR 구성안 로드맵을 검증 조건 중심의 제안으로 수정. 2027~2030 확정 일정이나 매출 전망이 아님.');
s=base(10,'K-녹조AX팀','서울시립대학교 · K-water 데이터 활용 공공기관 AI 프로젝트');
table(s,[['이름','담당'],['전종식','총괄·기관 협력·사업화'],['팀원C','디지털 트윈·경로 계획'],['팀원B','AI 학습·평가'],['팀원A','위치 보정 검증·선체 설계'],['팀원','처리 시간·서비스 검증·안전 기준']],{h:360,widths:[260,892]});
note(s,'팀은 기관 협력, AI, 지도 위치 보정, 디지털 트윈과 서비스 검증 역할을 나누어 개발하고 있습니다. K-water가 제공한 데이터를 바탕으로 현장 업무에 필요한 서비스로 발전시키는 것이 목표입니다.','기존 IR 초안 팀 역할. ICAK·KIND 협력 체결 근거는 확인되지 않아 협력 기관으로 표시하지 않음.');
s=base(11,'녹조 대응의 다음 판단을 더 빠르게','K-녹조 원스톱 AX');
text(s,'현장 실증에서\n함께 확인하겠습니다',64,245,1152,175,60,true,blue);
text(s,'지도 산출 시간과 심각 구역 탐지\n현장 대응에 필요한 위치 정확도',64,480,1152,110,32);
note(s,'저희는 빠른 지도 산출을 현장 대응의 다음 판단으로 연결하고자 합니다. 다음 실증에서 지도 산출 시간, 심각 구역 탐지, 위치 정확도를 함께 확인하겠습니다. 감사합니다.','기관 실증 제안. 본문 12장, 발표 약 5분 목표.');
s=base(12,'평가 수치는 조건에 따라 달라집니다','부록 A · 같은 모델의 평가 집단과 임계값을 구분');
table(s,[['평가 집단','컷 수','unet-s42 녹조 IoU'],['12일 heldout12','2,601','69.1%'],['시험 2일 test2','423','54.6%'],['시험 2일, τ=0.90','423','48.6%'],['전체 24일, 학습일 포함','5,250','66.6%']],{h:320});
text(s,'4클래스 평균 IoU 0.87~0.89와 녹조 단독 IoU를 구분합니다',64,587,1152,56,25,false,blue);
note(s,'동일한 unet-s42도 시험일과 임계값에 따라 결과가 달라집니다. heldout12는 보고서의 집단 이름으로, 독립적인 현장 실측 정답을 뜻하지 않습니다. 날짜별 NDCI 기준이 섞인 라벨은 실제 녹조 정확도와 별도로 점검해야 합니다.',evalSource+' 및 문서/분석/팀원저장소_nokjonuri_분석_20261113.md. 팀원 보고 IoU 약 0.25는 미재현이므로 이 표에 혼합하지 않음.');
s=base(13,'Sequoia 확장 검증의 범위','부록 B · 밴드 차이와 수면 사진의 위치를 보강');
table(s,[['비행','AI 녹조 면적','위성 비교'],['10/15 11시','80%','같은 날·같은 시각'],['10/7 오전','77%','다음 날'],['10/7 오후','81%','다음 날'],['10/2 11시','3%','같은 날·같은 시각']],{h:300});
text(s,'717nm 목표는 위성 보간 가정 · 10/2와 나머지는 변환식 학습 제외일이 다름\n10/2 위치 오차 중앙 32m, p90 132m · 현장 독립 정답 기반 정확도 미측정',64,550,1152,100,23,false,mute);
note(s,'735nm RedEdge를 717nm 상당으로 변환하고 풀리지 않은 사진 위치를 보강한 결과다. 10/15·10/7은 10/15를 제외한 식, 10/2는 10/2·10/15를 모두 제외한 식을 썼으므로 동일 변환식의 공통 홀드아웃 시험으로 해석할 수 없다. 일반적인 보강 검증 중심 오차 중앙 9~12m지만 10/2는 32m로 더 나쁘다. 변환식은 10/22 녹조 장면을 놓치는 한계도 기록돼 있다.',seqSource);
s=base(14,'기술 권리와 사용 조건','부록 C · 사업화 전 확인할 사항');
rows(s,['특허   기존 초안에는 출원 없음으로 기재','권리 귀속   학교·K-water·팀의 소유 및 사용 범위 확인 필요','계약 조건   데이터 재사용, 모델 배포, 로열티 조건 협의 필요']);
note(s,'기존 초안의 기술 보호 항목을 정리했다. 현재 상태를 특허 등록 또는 독점권 보유로 표현하지 않는다. 법률 검토나 권리 확인을 수행한 자료가 아니다.','기존 IR 초안 기술 보호 항목.');
s=base(15,'수익 추정에 필요한 입력','부록 D · 계약과 가격 확정 전에는 매출을 예측하지 않습니다');
rows(s,['구독 매출   유료 수역 수 × 수역당 연간 구독료','회당 매출   유료 분석 건수 × 회당 단가','비용   연산·저장·지원 인력·현장 운영비'],{gap:105});
text(s,'계약 매출과 가격은 확인되지 않았습니다. 5개년 수치는 아직 제시하지 않습니다',64,590,1152,56,24,false,mute);
note(s,'기존 초안은 현재 매출 없음이라고 적었으나 이번 편집에서는 계약·매출 증빙을 별도로 확인하지 않았다. 따라서 매출이 0이라고 새로 확정하지 않고, 확인되지 않았다고 표현했다. 수익 산식은 중복 청구 없이 상품별로 구분해야 한다.','기존 IR 구성안 및 양식 초안 BM·매출 항목.');
s=base(16,'해외 확대는 국내 실증 이후 검토','부록 E · 제안 단계');
rows(s,['선행 조건   국내 기관의 반복 도입과 현장 성능 확보','확인 대상   현지 수역·센서·운영 기준·구매 주체','협력 후보   ICAK·KIND 연계 가능성 검토']);
text(s,'협력 체결, 진출 국가, 해외 실증 일정은 확인되지 않았습니다',64,590,1152,56,24,false,mute);
note(s,'ICAK·KIND는 기존 초안의 협업 추진 후보이지 체결된 파트너로 확인된 것이 아니다. 해외 시장 규모나 일정은 제시하지 않는다.','기존 IR 구성안 글로벌 진출 제안.');
s=base(17,'기관 관계와 협력 범위','부록 F · 현재 근거와 추진 구상을 구분');
table(s,[['기관','자료에 기재된 관계'],['한국수자원공사','공공기관 AI 프로젝트·드론 데이터 제공'],['서울시립대학교','팀 소속·산학협력'],['ICAK·KIND','해외 진출 협력 후보, 체결 미확인']],{h:300,widths:[350,802]});
note(s,'데이터 제공과 소속 관계를 투자, 구매 계약 또는 공동 사업 계약으로 확대 해석하지 않는다.','기존 IR 초안 팀·협업 기관 항목.');
s=base(18,'다음 자금의 사용 우선순위','부록 G · 조달 금액과 집행 예산은 미확정');
rows(s,['우선 검증   타 수역·계절 데이터와 독립 정답 확보','운영 기반   기관 실증의 연산·지원 비용 측정','후속 개발   협력 방식 결정 후 제거선 시제품·안전 검증']);
note(s,'목표 투자 금액은 정해지지 않았다. 기술·사업 검증에 필요한 용도를 제안한 것이며 집행 승인이나 확정 예산이 아니다.','기존 IR 구성안 자금 사용 계획.');
s=base(19,'도입 판단에 필요한 다음 증거','부록 H · 후속 협의 항목');
rows(s,['기술   같은 변환식과 고정 임계값으로 다른 날짜 재검증','현장   최신 위치 정확도와 담당자의 대응 의사결정 평가','사업   기관의 도입 의사·가격·권리 조건 확인']);
text(s,'손익분기점과 회수 전략은 매출·비용 근거가 확보된 뒤 산정합니다',64,585,1152,60,24,false,blue);
note(s,'기존 빈 EXIT·손익분기 장표를 실제 도입 판단에 필요한 자료로 대체했다. 기약 없는 회수 시점이나 수익률을 가정하지 않았다.','기존 IR 구성안 미정 항목 및 '+seqSource);
await (await PresentationFile.exportPptx(p)).save(TMP+'/candidate.pptx');
for(const [i,slide] of p.slides.items.entries()) await fs.writeFile(`${TMP}/final/slide-${i+1}.png`,Buffer.from(await (await p.export({slide,format:'png',scale:1})).arrayBuffer()));
const {finalizePresentation}=await import(pathToFileURL(SKILL+'/container_tools/artifact_tool_utils.mjs').href);
const result=await finalizePresentation({workspaceDir:ROOT,candidatePath:TMP+'/candidate.pptx',finalPath:OUT,pythonExecutable:RUNTIME+'/python/python.exe',integrityValidatorPath:SKILL+'/container_tools/inspect_presentation_package_integrity.py',layoutValidatorPath:SKILL+'/container_tools/inspect_presentation_layout_geometry.py',layoutArgs:['--expected-slide-size-emu','12192000,6858000','--validate-heading-fit',...[3,4,5,10,11,13,14,18].flatMap(n=>['--require-native-table-slide',String(n)])],explicitTotalSlideCount:20,requiredNativeTableOwnerSlides:[3,4,5,10,11,13,14,18],fontPolicy:{basis:'design',families:['맑은 고딕']},verifyArtifactToolImport:true,receiptPath:TMP+'/validation-v4.json'});
console.log(JSON.stringify(result));




