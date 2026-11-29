async function checkNotificationsWorkflow(){
 const field=document.querySelector('.notification-form textarea'),label=field.closest('label');
 if(field.getBoundingClientRect().width<label.getBoundingClientRect().width-2||field.getBoundingClientRect().height<100)throw Error('Message field must fill form width');
 if(getComputedStyle(label).display!=='grid'||getComputedStyle(field).backgroundColor!=='rgb(20, 26, 33)')throw Error('Message styling');
 const a=Alpine.$data(document.body);clearInterval(a.timer);let rows=[];let last=null;
 a.request=async(path='',method='GET',data)=>{if(method==='POST'){last=data;rows=[{id:'demo',text:data.text,scheduled_at:new Date().toISOString(),status:'pending',last_attempt_at:null,sent_at:null,error:null}];return rows[0];}if(method==='DELETE'){rows[0].status='cancelled';return null;}return rows;};
 a.error='';a.text='Production complete';a.delay='2';a.unit='hours';await a.create();await a.$nextTick();
 if(last.delay!==2||last.unit!=='hours'||rows[0].text!=='Production complete')throw Error('Reminder input');
 if(!document.body.textContent.includes('Production complete')||a.text!=='')throw Error('Reminder created');
 await a.cancel(rows[0]);await a.$nextTick();if(a.items[0].status!=='cancelled')throw Error('Cancel reminder');
 if(document.documentElement.scrollWidth>innerWidth+1)throw Error('Notifications overflow');
 return 'PASS: notification scheduling and cancellation';
}
