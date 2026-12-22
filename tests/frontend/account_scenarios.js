function prepareAccountPreview() {
  const app = Alpine.$data(document.body);
  app.user = {username: 'Demo user', is_superuser: false};
  app.error = '';
}
function checkAccountLayout() {
  const cards = [...document.querySelectorAll('.account-settings-card')];
  if (cards.length !== 3 || document.documentElement.scrollWidth > innerWidth + 1)
    throw Error('Account layout');
  for (const card of cards) {
    const bounds = card.getBoundingClientRect();
    for (const input of card.querySelectorAll('input,select')) {
      const rect = input.getBoundingClientRect();
      if (rect.left < bounds.left || rect.right > bounds.right)
        throw Error('Account input overflow');
    }
  }
  const first=cards[0].getBoundingClientRect(),second=cards[1].getBoundingClientRect();
  if(innerWidth>1000&&second.left<first.right)throw Error('Desktop settings share a row');
  if(innerWidth<=1000&&second.top<first.bottom)throw Error('Mobile settings stack');
  return 'PASS: account settings cards';
}

async function checkProductionDefaultsWorkflow(){
  const app=Alpine.$data(document.body),original=window.fetch;
  let saved={buy_broker_fee:'2.1',facility_tax:'0.25',system_cost_index:'6.123456'};
  window.fetch=async(url,options={})=>{
    if(!String(url).endsWith('/accounts/production-defaults'))throw Error('Unexpected defaults URL');
    if(options.method==='PUT')saved=JSON.parse(options.body);
    return new Response(JSON.stringify(saved),{status:200});
  };
  try{
    await app.loadProductionDefaults();await app.$nextTick();
    if(app.productionDefaults.buy_broker_fee!=='2.1'||!app.productionDefaultsLoaded)throw Error('Defaults did not load');
    app.productionDefaults.facility_tax='1.5';
    document.querySelector('.account-production-defaults form').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));
    await new Promise(resolve=>setTimeout(resolve,50));
    if(saved.facility_tax!=='1.5'||!app.message.includes('saved'))throw Error('Account production defaults not saved');
    app.productionDefaults={buy_broker_fee:'0',facility_tax:'0',system_cost_index:'0'};
    await app.loadProductionDefaults();
    if(app.productionDefaults.facility_tax!=='1.5'||app.productionDefaults.system_cost_index!=='6.123456')throw Error('Defaults did not reload precisely');
    return 'PASS: account production defaults load, save and reload';
  }finally{window.fetch=original;}
}

async function checkInventionSkillsWorkflow(){
  const app=Alpine.$data(document.body),original=window.fetch;
  let saved={laser_physics:3,high_energy_physics:3,amarr_encryption_methods:3};
  window.fetch=async(url,options={})=>{
    if(!String(url).endsWith('/accounts/invention-skills'))throw Error('Unexpected skills URL');
    if(options.method==='PUT')saved=JSON.parse(options.body).levels;
    return new Response(JSON.stringify({levels:saved}),{status:200});
  };
  try{
    await app.loadInventionSkills();await app.$nextTick();
    if(!app.inventionSkillsLoaded||app.inventionSkills.laser_physics!==3)throw Error('Default skills');
    const controls=[...document.querySelectorAll('[data-invention-skill]')];
    if(controls.length!==32)throw Error('Full skill catalog missing');
    for(const tab of document.querySelectorAll('[data-skill-tab]')){tab.click();await app.$nextTick();await new Promise(resolve=>setTimeout(resolve,30));const panel=document.getElementById(tab.getAttribute('aria-controls'));if(!panel||panel.getBoundingClientRect().height===0)throw Error('Skill tab failed');}
    document.querySelector('[data-skill-tab=Physics]').click();await app.$nextTick();
    if(controls.some(control=>control.value!=='3'))throw Error('Default skill selection must be III');
    app.inventionSkills.laser_physics=5;
    await app.saveInventionSkills();await app.loadInventionSkills();
    if(app.inventionSkills.laser_physics!==5||saved.high_energy_physics!==3)throw Error('Skill save/reload');
    await app.$nextTick();
    return 'PASS: skill tabs, default III, save and reload';
  }finally{window.fetch=original;}
}
