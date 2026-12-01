async function checkProductionWorkflow(){
  const a=Alpine.$data(document.body), original=window.fetch,originalApi=a.requestApi;
  let rows=[],sequence=0;
  const recalc=row=>{const t={invention:null,materials:null,manufacturing:null,income:null};for(const e of row.entries)t[e.kind]=(Number(t[e.kind])||0)+Number(e.amount);t.cost=Number(t.invention)+Number(t.materials)+Number(t.manufacturing);t.balance=Number(t.income)-t.cost;t.margin=t.cost?t.balance/t.cost*100:null;row.totals=t;return row;};
  window.fetch=async(url,options={})=>{
    const method=options.method||'GET',body=options.body?JSON.parse(options.body):null;
    if(String(url).includes('/catalog/names'))return new Response(JSON.stringify({names:{34:'Tritanium'},missing_type_ids:[]}),{status:200});
    if(String(url).includes('/catalog/items'))return new Response(JSON.stringify({items:[{type_id:10,name:'Example Rig II'}]}),{status:200});
    if(method==='GET'&&String(url).includes('?'))return new Response(JSON.stringify(rows),{status:200});
    let result;
    if(method==='POST'&&url==='/api/v1/productions'){result=recalc({...body,id:'batch',name:'Example Rig II',entries:[]});rows=[result];}
    else if(String(url).endsWith('/purchase-list')){if(body.kind==='materials'&&(body.manufacturing_runs!==125||'units' in body))throw Error('Must send entered manufacturing runs, not planned units');return new Response(JSON.stringify({materials:[{type_id:34,quantity:body.kind==='invention'?10:20}],description:'Purchase materials',stale:false}),{status:200});}
    else if(String(url).endsWith('/estimate'))result={amount:body.decryptor_id===null?'200':'123.45',description:'Market estimate',stale:false,complete_comparison:true,decryptor_options:[{decryptor_id:null,name:'No decryptor',estimated_cost:'200',is_best:false},{decryptor_id:34201,name:'Accelerant',estimated_cost:'123.45',is_best:true}]};
    else if(String(url).endsWith('/entries')){rows[0].entries.push({...body,id:'e'+(++sequence),created_at:new Date().toISOString()});result=recalc(rows[0]);}
    else if(String(url).includes('/entries/')){const id=String(url).split('/').pop();if(method==='DELETE')rows[0].entries=rows[0].entries.filter(e=>e.id!==id);else Object.assign(rows[0].entries.find(e=>e.id===id),body);result=recalc(rows[0]);}
    else if(method==='PUT'){Object.assign(rows[0],body);result=rows[0];}
    else result=rows[0];
    return new Response(JSON.stringify(result),{status:200});
  };
  try{
    a.startCreate();a.searchText='Example';await a.search();await a.$nextTick();
    const editor=document.querySelector('.production-editor');
    if(getComputedStyle(editor).overflowY==='hidden')throw Error('Blueprint suggestions clipped by editor');
    a.choose(a.matches[0]);await a.create();
    if(!a.selected||a.selected.units!==null||a.selected.entries.length)throw Error('Empty production');
    const marketToggle=document.querySelector('.production-market-settings summary');
    if(!getComputedStyle(marketToggle,'::after').content.includes('Show')||getComputedStyle(marketToggle).listStyleType!=='none')throw Error('Native arrows not replaced with Show buttons');
    marketToggle.click();await a.$nextTick();if(!getComputedStyle(marketToggle,'::after').content.includes('Hide'))throw Error('Hide toggle label missing');
    marketToggle.click();await a.$nextTick();
    if(!document.querySelector('.production-details').open)throw Error('Batch details must start expanded');
    const saveBar=document.querySelector('.production-save-bar');
    window.scrollTo(0,document.body.scrollHeight);await new Promise(resolve=>setTimeout(resolve,50));
    const saveBounds=saveBar.getBoundingClientRect();
    if(saveBounds.top<0||saveBounds.bottom>innerHeight||saveBar.querySelector('button').form?.id!=='production-details-form')throw Error('Save details must remain visible while scrolling and submit its form');
    window.scrollTo(0,0);

    if([...document.querySelectorAll('.production-list-heading+* th, .market-panel th')].some(th=>th.textContent.trim()==='BPC runs'))throw Error('Unused BPC runs column must be removed');
    if(document.querySelector('input[x-model="details.actual_runs"]'))throw Error('Stored BPC runs field must be removed');
    if(document.querySelectorAll('input[x-model="purchaseRuns"]').length!==1)throw Error('Manufacturing runs input must appear once');
    await a.copyMaterials('materials');
    if(!a.error.includes('manufacturing runs'))throw Error('Empty runs must be rejected without entered runs');
    a.error='';
    const shopping=document.querySelector('.standalone-shopping'),runsField=shopping.querySelector('.production-shopping-runs input');
    if(runsField.getBoundingClientRect().width<180||!shopping.querySelector('.production-action-group'))throw Error('Standalone shopping layout is cramped');
    a.details.units='150';a.purchaseRuns='125';
    if('actual_runs' in a.buildDetailsPayload())throw Error('Legacy runs must not be submitted with details');
    const originalWrite=Object.getOwnPropertyDescriptor(navigator,'clipboard');
    let copied='';Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>{copied=text;}}});
    try {
      await a.copyMaterials('invention');if(copied!=='Tritanium\t10')throw Error('Invention purchase list');
      await a.copyMaterials('materials');if(copied!=='Tritanium\t20'||a.selected.entries.length)throw Error('Manufacturing purchase must not create expenses');
    } finally {if(originalWrite)Object.defineProperty(navigator,'clipboard',originalWrite);else delete navigator.clipboard;}
    await a.prepareExpense('invention');
    if(a.entry.kind!=='invention'||a.estimateUnits!=='150'||a.entry.amount!=='123.45')throw Error('Invention expense preparation');
    await a.prepareExpense('materials');
    if(a.entry.kind!=='materials'||a.estimateRuns!=='125'||a.entry.amount!=='123.45')throw Error('Actual material quantity preparation');
    await a.prepareExpense('manufacturing');
    if(a.entry.kind!=='manufacturing'||a.estimateRuns!=='125'||a.entry.amount!=='123.45')throw Error('Production installation expense preparation');
    if(![...document.querySelectorAll('.production-purchases button')].some(b=>b.textContent.includes('Fill production expense')))throw Error('Missing production expense action');
    const tones=['invention','materials','manufacturing'].map(kind=>getComputedStyle(document.querySelector('.production-purchases .'+kind+'-action')).backgroundColor);
    if(new Set(tones).size!==3)throw Error('Expense category buttons must use distinct colors');
    a.resetEntry('invention');
    a.estimateUnits='150';
    await new Promise(resolve=>setTimeout(resolve,400));await a.$nextTick();
    if(a.entry.amount!==''||a.inventionOptions.length!==2||a.selected.entries.length)throw Error('Choices must load before fill without inserting amount');
    if(a.decryptorChoice!=='34201')throw Error('Best decryptor must be selected by default');
    const picker=document.querySelector('.decryptor-picker');picker.open=true;await a.$nextTick();
    for(const row of document.querySelectorAll('.decryptor-option')){
      const radio=row.querySelector('input').getBoundingClientRect();
      const icon=[...row.querySelectorAll('img,svg')].find(el=>getComputedStyle(el).display!=='none').getBoundingClientRect();
      const name=row.querySelector('strong').getBoundingClientRect();
      if(!(radio.right<=icon.left+1&&icon.right<=name.left+1)||row.getBoundingClientRect().height>95)
        throw Error('Decryptor options must be compact horizontal rows');
    }

    const none=document.querySelector('input[name="expense-decryptor"][value="none"]');
    none.click();await a.$nextTick();
    if(a.entry.amount!=='')throw Error('Choosing a decryptor filled amount prematurely');
    if(a.decryptorChoice!=='none')throw Error('Radio choice not applied');
    if(!document.querySelector('.decryptor-option img')||!document.querySelector('.decryptor-option svg'))throw Error('Missing decryptor icons');
    await a.estimate();
    if(a.entry.amount!=='200'||a.selected.entries.length)throw Error('Fill must use chosen no decryptor');
    picker.open=true;document.querySelector('input[name="expense-decryptor"][value="34201"]').click();await a.$nextTick();
    if(a.entry.amount!=='200')throw Error('Selection must preserve entered amount until Fill');
    await a.estimate();
    if(a.entry.amount!=='123.45')throw Error('Fill must use selected decryptor');
    await a.saveEntry();
    for(const amount of ['50','100']){a.resetEntry('income');a.entry.amount=amount;await a.saveEntry();}
    if(Number(a.selected.totals.income)!==150)throw Error('Partial sales do not accumulate');
    a.details.units='300';a.details.actual_units='275';await a.saveDetails();
    if(a.selected.entries.length!==3||a.selected.units!==300||a.selected.actual_units!==275)throw Error('Batch extension changed expenses');
    a.editEntry(a.selected.entries[2]);a.entry.amount='110';await a.saveEntry();
    if(a.selected.totals.income!==160)throw Error('Income correction');
    const oldConfirm=window.confirm;window.confirm=()=>true;try{await a.removeEntry(a.selected.entries[1]);}finally{window.confirm=oldConfirm;}
    if(a.selected.totals.income!==110)throw Error('Income deletion');
    a.selected=null;await a.load();await a.open(a.items[0]);await a.$nextTick();
    if(a.selected.entries.length!==2||a.busy)throw Error('Reopen history');
    const oldAmount=a.entry.amount;a.requestApi=async()=>{throw Error('Temporary failure');};await a.estimate();
    if(!a.error||!a.selected||a.entry.amount!==oldAmount)throw Error('Failure lost entry');
    return 'PASS: empty production, estimates, additional batch, partial income and corrections';
  }finally{clearTimeout(a.optionsTimer);a.optionsSequence++;window.fetch=original;a.requestApi=originalApi;}
}


async function checkProductionChainWorkflow(){
  const a=Alpine.$data(document.body),original=window.fetch,oldClipboard=Object.getOwnPropertyDescriptor(navigator,'clipboard');
  const requests=[];
  const settings={hub_id:'jita',material_order_type:'sell',buy_broker_fee:'0',facility_tax:'1',system_cost_index:'2'};
  const stage=(id,type_id,name,parent_id,runs,units,materials)=>({id,type_id,name,parent_id,manufacturing_runs:runs,units_per_run:units,required_units:runs*units,actual_units:null,status:'in_progress',comment:'',materials,settings,estimated_materials:'12',estimated_manufacturing:'3',estimated_invention:'0',requires_invention:parent_id?false:true});
  const root=stage('root',10,'Final product',null,3,10,[{type_id:20,name:'Component',quantity_per_run:2,supplied_by:'component'}]);
  const component=stage('component',20,'Component','root',3,2,[{type_id:34,name:'Tritanium',quantity_per_run:4,supplied_by:null}]);
  const row={id:'chain-demo',type_id:10,name:'Final product',units:30,actual_units:null,status:'in_progress',comment:'',estimate_settings:{...settings,buy_broker_fee:'2.1',facility_tax:'0.25',system_cost_index:'6'},entries:[],stages:[root,component],chain_warnings:[],totals:{cost:0,income:null,balance:0,margin:null}};
  window.fetch=async(url,options={})=>{
    const body=options.body?JSON.parse(options.body):null,method=options.method||'GET';requests.push({url:String(url),body,method});
    let result=row;
    if(String(url).includes('/catalog/names'))result={names:{34:'Tritanium'},missing_type_ids:[]};
    else if(String(url).endsWith('/estimate'))result={amount:'42.00',description:'Stage-only estimate',decryptor_options:[],stale:false,complete_comparison:true};
    else if(String(url).endsWith('/purchase-list'))result={materials:[{type_id:34,quantity:12}],description:'Purchased inputs only',stale:false};
    else if(String(url).endsWith('/source')){const target=row.stages.find(stage=>stage.id===String(url).split('/').at(-2));row.stages.find(stage=>stage.id===target.parent_id).materials.find(material=>material.supplied_by===target.id).buy_instead=body.source==='buy';}
    else if(String(url).includes('/stages/')&&method==='PUT')Object.assign(row.stages.find(stage=>stage.id===String(url).split('/').pop()),body);
    else if(String(url).includes('/entries')&&method==='POST')row.entries.push({...body,id:'expense-one',created_at:new Date().toISOString()});
    else if(String(url).includes('/entries/')&&method==='PUT')Object.assign(row.entries[0],body);
    return new Response(JSON.stringify(result),{status:200});
  };
  Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>{if(text!=='Tritanium\t12')throw Error('Wrong stage shopping list');}}});
  try{
    const manual={...row,stages:[]};a.select(manual);await a.$nextTick();
    if(a.buyBroker!=='2.1'||a.facilityTax!=='0.25'||a.systemIndex!=='6')throw Error('New production defaults not applied');
    a.items=[row];a.select(row);await a.$nextTick();
    const buttons=[...document.querySelectorAll('.production-stage-main')];
    if(buttons.length!==2)throw Error('Production stages missing');
    buttons.find(button=>button.textContent.includes('Component')&&!button.textContent.includes('Final assembly')).click();await a.$nextTick();
    if(a.selectedStageId!=='component'||a.stageDetails.manufacturing_runs!=='3')throw Error('Stage selection did not set quantity');
    if(document.querySelectorAll('input[x-model="purchaseRuns"]').length)throw Error('Duplicate stage runs input');
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
    const visibleRuns=[...document.querySelectorAll('input[x-model="stageDetails.manufacturing_runs"],input[x-model="estimateUnits"]')].filter(input=>input.getBoundingClientRect().width>0);
    if(visibleRuns.length!==1||document.querySelectorAll('.production-purchases select[x-model="hub"]').length!==1)throw Error('Duplicated controls: runs='+visibleRuns.length+', hubs='+document.querySelectorAll('.production-purchases select[x-model="hub"]').length+', fields='+visibleRuns.map(input=>input.getAttribute('x-model')).join(','));
    if(document.querySelector('.production-stage-editor .invention-action')?.getBoundingClientRect().width>0)throw Error('Invention actions visible for standard component');
    a.stageDetails.manufacturing_runs='4';await a.$nextTick();
    await a.copyMaterials('materials');
    if(requests.find(request=>request.url.endsWith('/purchase-list'))?.body.stage_id!=='component'||requests.find(request=>request.url.endsWith('/purchase-list'))?.body.manufacturing_runs!==4)throw Error('Shopping targeted wrong stage');
    await a.prepareExpense('manufacturing');
    if(a.entry.amount!=='42.00')throw Error('Stage job expense not filled');
    await a.saveEntry();
    if(a.selected.entries.length!==1||a.selected.entries[0].stage_id!=='component')throw Error('Stage expense not linked');
    a.editEntry(a.selected.entries[0]);a.assignEntryStage('root');
    if(a.editingId!=='expense-one'||a.entry.amount!=='42.00')throw Error('Changing entry stage discarded transaction');
    await a.saveEntry();
    if(a.selected.entries.length!==1||a.selected.entries[0].stage_id!=='root')throw Error('Moving expense duplicated costs');
    await a.setStageSource(a.selected.stages[1],'buy');
    if(a.isStageActive('component')||a.selected.stages.length!==2)throw Error('Buy change discarded branch or did not disable production');
    await a.undoSourceChange();
    if(!a.isStageActive('component')||a.selected.entries.length!==1)throw Error('Undo did not restore build or duplicated ledger');
    a.selectStage('root');await a.$nextTick();
    if(document.querySelector('input[x-model="stageDetails.actual_units"]'))throw Error('Duplicate final actual-output input');
    a.stageDetails.manufacturing_runs='5';a.stageDetails.actual_units='48';await a.saveStage();
    if(a.selectedStage.manufacturing_runs!==5||a.selected.units!==30)throw Error('Stage edit changed original planned final units');
    await a.$nextTick();
    return 'PASS: production chain selection, stage estimates, Multibuy, transaction reassignment and stage quantities';
  }finally{
    window.fetch=original;
    if(oldClipboard)Object.defineProperty(navigator,'clipboard',oldClipboard);else delete navigator.clipboard;
  }
}
