async function checkCalculatorWorkflow(){
  const a=Alpine.$data(document.body),original=window.fetch;
  let importedPlan=null;
  const requests=[],oldStorage=localStorage.getItem('eve-manufacturing.settings.v1.live');
  if(!document.querySelector('[x-model="form.build_materials_if_cheaper"]'))throw Error('Recursive sourcing checkbox missing');
  if(!a.calculator||a.page.items.length)throw Error('Calculator must not load all opportunities on entry');
  window.fetch=async(url,options={})=>{
    requests.push(String(url));
    if(String(url).includes('/productions/from-calculator')){importedPlan=JSON.parse(options.body);return new Response(JSON.stringify({id:'chain-demo'}),{status:201});}
    if(String(url).includes('/catalog/items'))return new Response(JSON.stringify({items:[{type_id:2048,name:'Damage Control II'},{type_id:31796,name:'Medium Core Defense Field Extender II'}]}));
    if(String(url).includes('/manufacturing/opportunities'))throw Error('Calculator made a bulk request');
    if(String(url).includes('/catalog/names'))return new Response(JSON.stringify({names:{34:'Tritanium'},missing_type_ids:[]}));
    if(String(url).includes('/manufacturing/calculator/')){const result=a.demoPage(a.form,0),item=result.items[0];result.batch={runs:3,units:3,materials:item.materials,material_cost:100,base_job_cost:5,facility_tax:0,system_cost:0,job_cost:5,invention_cost:0,procurement_broker_fee:0,total_cost:105,gross_revenue:200,sales_tax:14,sales_broker_fee:0,net_revenue:186,profit:81,margin_pct:81,covered_units:3};result.batch.sourcing_plan={materials:[{type_id:34,quantity:3,source:'build',cost:10,broker_fee:0,manufacturing_runs:2,produced_units:4,children:[{type_id:35,quantity:2,source:'buy',cost:2,broker_fee:0,children:[]}]}],savings:90,warnings:[]};return new Response(JSON.stringify(result));}
    if(String(url).includes('/invention/'))return new Response(JSON.stringify({queued:true}));
    return new Response(JSON.stringify({}));
  };
  try{
    a.blueprint.name='Damage Control II Blueprint';a.invalidateBlueprint();await a.searchBlueprint();
    a.blueprintKey({key:'ArrowDown',preventDefault(){}});a.blueprintKey({key:'Enter',preventDefault(){}});
    if(!requests.some(url=>url.includes('/catalog/items')&&url.includes('include_ships=true')))throw Error('Calculator ship search missing');
    if(requests.some(url=>url.includes('/catalog/items')&&url.includes('meta_group_ids')))throw Error('Manual search limited to mass-production meta groups');
    if(Number(a.blueprint.type_id)!==2048||a.blueprintOpen)throw Error('Blueprint keyboard selection');
    await a.$nextTick();const icon=document.querySelector('.calculator-selected-icon');
    if(!icon||!icon.src.includes('/2048/icon')||!document.getElementById('calculator-blueprint').classList.contains('has-item-icon'))throw Error('Selected blueprint icon is missing');
    if(requests.some(url=>url.includes('/manufacturing/')))throw Error('Selection calculated before Show results');
    await a.$nextTick();const input=document.getElementById('calculator-blueprint');input.dispatchEvent(new FocusEvent('focus'));await a.$nextTick();await new Promise(resolve=>setTimeout(resolve,50));
    if(document.getElementById('calculator-matches').getBoundingClientRect().height>0)throw Error('Selected blueprint reopened suggestions');
    a.blueprint.name='Damage';a.invalidateBlueprint();await a.searchBlueprint();await a.$nextTick();
    const suggestions=document.getElementById('calculator-matches').getBoundingClientRect(),runs=document.querySelector('[aria-label="Manufacturing runs"]').getBoundingClientRect();
    if(suggestions.bottom>runs.top)throw Error('Suggestions cover manufacturing runs');
    document.querySelector('.calculator-heading h1').click();await a.$nextTick();
    if(a.blueprintOpen)throw Error('Outside click did not close suggestions');
    input.focus();a.blueprintOpen=false;input.dispatchEvent(new KeyboardEvent('keydown',{key:'Control',ctrlKey:true,bubbles:true}));await a.$nextTick();await new Promise(resolve=>setTimeout(resolve,50));
    if(!a.blueprintOpen||!a.blueprintMatches.length||a.blueprint.name!=='Damage')throw Error('Ctrl failed to reopen unchanged search');
    a.chooseBlueprint({type_id:2048,name:'Damage Control II'});await a.$nextTick();
    input.dispatchEvent(new KeyboardEvent('keydown',{key:'Control',ctrlKey:true,bubbles:true}));await a.$nextTick();
    if(!a.blueprintOpen||Number(a.blueprint.type_id)!==2048)throw Error('Ctrl cleared selected blueprint');
    a.chooseBlueprint({type_id:2048,name:'Damage Control II'});
    a.form.build_materials_if_cheaper=true;a.form.manufacturing_runs='3';a.form.sales_tax='7';a.form.material_hub_id='amarr';
    await a.$nextTick();document.querySelector('[form="calculator-form"][type=submit]').click();
    await new Promise(resolve=>setTimeout(resolve,100));await a.$nextTick();
    const request=requests.find(url=>url.includes('/manufacturing/calculator/2048'));
    if(document.querySelector('[x-model="form.min_margin"]')||document.querySelector('[x-model="form.rank_by"]'))throw Error('Candidate filters leaked into calculator');
    if(!request||!request.includes('build_materials_if_cheaper=true')||!request.includes('manufacturing_runs=3')||request.includes('min_margin')||!request.includes('sales_tax=7')||!request.includes('material_hub_id=amarr'))throw Error('Calculator settings not sent');
    await a.$nextTick();if(!document.querySelector('.calc-sourcing .material-name img')?.src.includes('/34/icon'))throw Error('Sourcing material icon missing');
    if(a.getVisibleSourcingNodes().length!==1)throw Error('Nested sourcing inputs should start collapsed');
    document.querySelector('.sourcing-expand').click();await a.$nextTick();if(a.getVisibleSourcingNodes().length!==2)throw Error('Sourcing ingredients did not expand');
    const sourcing=document.querySelector('.calc-sourcing').getBoundingClientRect(),summary=document.querySelector('.calculator-result>.calculator-result>section:first-child').getBoundingClientRect();
    if(Math.abs(sourcing.width-summary.width)>2)throw Error('Sourcing plan does not span result width');
    if(a.flattenSourcingPlan().length!==2||a.flattenSourcingPlan()[1].depth!==1)throw Error('Recursive sourcing tree missing');
    document.querySelector('.production-import-actions button').click();await new Promise(resolve=>setTimeout(resolve,60));await a.$nextTick();
    if(a.createdProductionId!=='chain-demo'||Number(importedPlan?.settings?.manufacturing_runs)!==3||importedPlan.type_id!==2048)throw Error('Production plan import missing applied settings');
    if(a.page.items.length!==1||a.page.items[0].type_id!==2048)throw Error('Calculator result not scoped');
    a.blueprint.name='Medium';a.invalidateBlueprint();await a.load();
    if(!a.error||a.page.items[0].type_id!==2048||!a.hasChanges)throw Error('Typing lost applied result or caused broad calculation');
    a.chooseBlueprint({type_id:31796,name:'Medium Core Defense Field Extender II'});await a.load(false,0);
    if(a.page.items[0].type_id!==31796)throw Error('Selected item not changed');
    await a.$nextTick();window.scrollTo(0,document.body.scrollHeight);await new Promise(resolve=>setTimeout(resolve,30));
    const calculate=document.querySelector('[form="calculator-form"][type=submit]').getBoundingClientRect();
    if(calculate.top<0||calculate.bottom>innerHeight)throw Error('Calculate button not visible after scrolling');window.scrollTo(0,0);
    await a.prepareMarketInvention();
    if(!requests.some(url=>url.includes('/invention/31796/prepare?'))||requests.some(url=>url.includes('/invention/prepare?')))throw Error('Invention preparation must target only selected item');
    a.saveSettings();a.form=a.getDefaultSettings();a.blueprint={type_id:'',name:''};a.restoreSettings();
    if(!a.form.build_materials_if_cheaper||a.form.sales_tax!=='7'||Number(a.blueprint.type_id)!==31796)throw Error('Calculator persistence');
    if(localStorage.getItem('eve-manufacturing.settings.v1.live')!==oldStorage)throw Error('Calculator changed Opportunities preferences');
    return 'PASS: calculator search, single-item requests, shared settings, private browser namespace and scoped invention';
  }finally{window.fetch=original;}
}
