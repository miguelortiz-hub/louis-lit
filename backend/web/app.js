'use strict';
const $=id=>document.getElementById(id);
let snapshot=null, app=null, scope='global', draft=null, dirty=false, posting=false, editing=null, refreshing=false, noticeUntil=0;
const labels={fisica:'Persona física',privada:'Jurídica privada','por verificar':'Perfil por actualizar'};
const escapeHtml=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function message(text,error=false){$('banner').textContent=text;$('banner').classList.toggle('error',error);noticeUntil=Date.now()+10000;}
function show(view){document.querySelectorAll('.view').forEach(e=>e.hidden=e.id!=='view-'+view);document.querySelectorAll('nav [data-view]').forEach(e=>e.classList.toggle('selected',e.dataset.view===(view==='case'?'cases':view)));window.scrollTo({top:0,behavior:'smooth'});}
function stateText(c){return !c.linked?'Por vincular':c.paused?'Avisos pausados':'Vinculado';}
function badge(c){return `<span class="badge ${c.linked&&!c.paused?'ready':'waiting'}">${stateText(c)}</span>`;}
function getAudience(){return scope==='global'?app.general:app.cases.find(c=>'case:'+c.id===scope)?.audience;}
function effective(){return draft?.inherit?app.general.effectiveIds:draft?.ids||[];}
function loadDraft(){const a=getAudience();if(!a)return;draft={inherit:a.inherit,ids:[...a.ids],version:a.version};dirty=false;renderAudience();}
function renderState(){if(!snapshot)return;const {settings:c,status:s,busy,hasCredentials}=snapshot;
 $('connectionBadge').textContent=c.verified?'Acceso comprobado':'Sin verificar';$('connectionBadge').classList.toggle('ready',c.verified);
 $('scheduleBadge').textContent=c.enabled?'Programación activa':'En pausa';$('scheduleBadge').classList.toggle('ready',c.enabled);
 $('telegramBadge').textContent=snapshot.telegramLinked?'Telegram vinculado':'Telegram sin vincular';$('telegramBadge').classList.toggle('ready',snapshot.telegramLinked);
 $('credentialState').textContent=hasCredentials?'El acceso está guardado en el servidor. Solo escribe los datos si necesitas cambiarlos.':'Guarda el usuario y contraseña del portal para empezar.';
 $('schedule').checked=c.enabled;$('schedule').disabled=busy||posting||!c.verified||!s.lastComplete;
 $('verify').disabled=busy||posting||!hasCredentials;$('review').disabled=busy||posting||!c.verified;$('catalog').disabled=busy||posting||!hasCredentials;
 document.querySelector('#credentials button[type=submit]').disabled=busy||posting;
 $('review').textContent=busy?'Revisión en curso…':'Revisar ahora';
 $('lastCheck').textContent=s.lastComplete?new Date(s.lastComplete).toLocaleString('es-MX',{timeZone:'America/Mexico_City'})+' · Ciudad de México':'Todavía no se ha completado una revisión.';
 $('detail').textContent=s.message||'Configura el acceso para empezar.';
 $('profilesState').textContent=Object.values(s.profiles||{}).map(p=>`${p.label}: ${p.recentCases??0} expedientes recientes`).join(' · ');
 $('uncertain').hidden=!snapshot.uncertainDeliveries;$('uncertain').textContent=`Hay ${snapshot.uncertainDeliveries} envíos sin confirmación de entrega. No se repiten automáticamente.`;
 if(Date.now()>noticeUntil){$('banner').textContent=busy?s.message:c.enabled?'Revisiones activas · 09:20 y 19:00 · Ciudad de México':s.message||'Configura la conexión para comenzar.';$('banner').classList.remove('error');}
}
function renderDirectory(){if(!app)return;$('directoryCount').textContent=`${app.contacts.length} contactos`;
 $('contactsList').innerHTML=app.contacts.map(c=>`<div class="directory-row"><div class="avatar">${escapeHtml(c.name.slice(0,1).toUpperCase())}</div><div class="person-main"><strong>${escapeHtml(c.name)}</strong><small>${escapeHtml(c.phone||'Cuenta administradora existente')}</small>${badge(c)}</div><div class="buttons">${c.owner?'':`<button data-edit="${c.id}">Editar</button>${c.linked?`<button class="danger" data-unlink="${c.id}">Desvincular</button>`:`<button data-invite="${c.id}">Generar invitación</button>`}`}</div></div>`).join('');
}
function renderAudience(){if(!app||!draft)return;const ids=effective(),inherited=scope!=='global'&&draft.inherit;
 $('audienceTitle').textContent=scope==='global'?'Lista general':`Expediente ${app.cases.find(c=>'case:'+c.id===scope)?.number||''}`;
 $('scope').value=scope;$('inheritRow').hidden=scope==='global';$('inherit').checked=draft.inherit;$('inherit').disabled=posting;
 $('slotCount').textContent=`${ids.length} / 3`;
 $('audienceHint').textContent=scope==='global'?'Estos contactos reciben las novedades de los expedientes que usan la lista general.':inherited?'Este expediente sigue los cambios de la lista general.':'Solo estas personas recibirán las novedades de este expediente. Dejar la lista vacía desactiva sus envíos.';
 $('selectedContacts').innerHTML=ids.map(id=>{const c=app.contacts.find(x=>x.id===id);return c?`<div class="person"><div class="avatar">${escapeHtml(c.name.slice(0,1).toUpperCase())}</div><div class="person-main"><strong>${escapeHtml(c.name)}</strong><small>${escapeHtml(c.phone||'Tu cuenta de Telegram')}</small>${badge(c)}</div>${inherited?'':`<button data-remove="${c.id}" aria-label="Quitar a ${escapeHtml(c.name)}" ${posting?'disabled':''}>Quitar</button>`}</div>`:'';}).join('')||'<div class="empty">Esta lista no tiene destinatarios. No enviará novedades hasta que agregues y guardes al menos uno.</div>';
 const choice=$('contactChoice').value;
 $('contactChoice').innerHTML='<option value="">Seleccionar contacto…</option>'+app.contacts.filter(c=>!ids.includes(c.id)).map(c=>`<option value="${c.id}">${escapeHtml(c.name)} · ${stateText(c)}</option>`).join('');
 if([...$('contactChoice').options].some(o=>o.value===choice))$('contactChoice').value=choice;
 $('contactChoice').disabled=posting||inherited||ids.length>=3;$('addSelected').disabled=posting||inherited||ids.length>=3||!$('contactChoice').value;
 $('saveAudience').disabled=posting||!dirty;$('resetAudience').disabled=posting||!dirty;
 $('savedState').textContent=dirty?'Tienes cambios sin guardar.':'Lista guardada en el servidor.';
}
function renderApp(){if(!app)return;$('caseCount').textContent=app.cases.length;$('preparedCount').textContent=app.bundles.length;$('linkedCount').textContent=app.contacts.filter(c=>c.linked).length;
 $('scope').innerHTML='<option value="global">Todos los expedientes · lista general</option>'+app.cases.map(c=>`<option value="case:${escapeHtml(c.id)}">${escapeHtml(c.number+' · '+c.court)}</option>`).join('');
 if(scope!=='global'&&!app.cases.some(c=>'case:'+c.id===scope))scope='global';
 if(!draft||!dirty)loadDraft();else renderAudience();renderCases();renderDirectory();
}
async function refresh(){if(refreshing)return;refreshing=true;try{const [s,a]=await Promise.all([fetch('/api/state',{cache:'no-store'}),fetch('/api/app',{cache:'no-store'})]);if(!s.ok)throw Error('No se pudo consultar el servidor.');snapshot=await s.json();renderState();renderPending();const data=await a.json();if(!a.ok)throw Error(data.error||'No se pudo cargar la app.');app=data;renderApp();}catch(e){message(e.message+' Comprueba que Tailscale esté conectado y recarga la página.',true);}finally{refreshing=false;}}
async function post(path,body={}){if(posting||!snapshot)throw Error('Espera a que termine la operación actual.');posting=true;renderState();renderAudience();try{const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':snapshot.csrf},body:JSON.stringify(body)});const data=await r.json();if(!r.ok)throw Error(data.error||'No se completó la acción.');return data;}finally{posting=false;renderState();renderAudience();}}
async function perform(path,body={},success=''){try{const data=await post(path,body);if(success)message(success);await refresh();return data;}catch(e){message(e.message,true);return null;}}
function confirmAction(title,text){$('confirmTitle').textContent=title;$('confirmText').textContent=text;$('confirmDialog').showModal();return new Promise(resolve=>{const finish=value=>{$('confirmDialog').close();$('confirmDialog').onclose=null;resolve(value);};$('confirmYes').onclick=()=>finish(true);$('confirmNo').onclick=()=>finish(false);$('confirmDialog').onclose=()=>resolve(false);});}
async function changeScope(next){if(dirty&&!await confirmAction('Cambios sin guardar','Si cambias de lista, se descartarán los cambios pendientes.')){$('scope').value=scope;return;}scope=next;loadDraft();show('recipients');}
document.addEventListener('click',e=>{const button=e.target.closest('[data-view]');if(button)show(button.dataset.view);});
document.querySelectorAll('#search,#profileFilter').forEach(e=>e.addEventListener('input',renderCases));
$('casesList').addEventListener('click',e=>{const b=e.target.closest('button[data-case]');if(b)changeScope('case:'+b.dataset.case);});
$('scope').addEventListener('change',e=>changeScope(e.target.value));
$('inherit').addEventListener('change',()=>{draft.inherit=$('inherit').checked;if(!draft.inherit&&!draft.ids.length)draft.ids=[...app.general.effectiveIds];dirty=true;renderAudience();});
$('contactChoice').addEventListener('change',renderAudience);
$('addSelected').addEventListener('click',()=>{const id=$('contactChoice').value;if(!id||draft.inherit||draft.ids.length>=3||draft.ids.includes(id))return;draft.ids.push(id);dirty=true;renderAudience();});
$('selectedContacts').addEventListener('click',e=>{const b=e.target.closest('[data-remove]');if(!b)return;draft.ids=draft.ids.filter(id=>id!==b.dataset.remove);dirty=true;renderAudience();});
$('resetAudience').addEventListener('click',loadDraft);
$('saveAudience').addEventListener('click',async()=>{if(!effective().length&&!await confirmAction('Guardar sin destinatarios','Esta lista no enviará novedades a nadie. Puedes agregar destinatarios después.'))return;try{const a=await post('/api/audience',{scope,inherit:draft.inherit,ids:draft.inherit?[]:draft.ids,version:draft.version});draft={inherit:a.inherit,ids:a.ids,version:a.version};dirty=false;message('Destinatarios guardados. Se aplicarán a las próximas novedades.');await refresh();}catch(e){message(e.message,true);}});
function cancelEdit(){editing=null;$('contactForm').reset();$('contactFormTitle').textContent='Registrar un contacto';$('saveContact').textContent='Registrar contacto';$('cancelEdit').hidden=true;$('contactPhone').readOnly=false;}
$('cancelEdit').addEventListener('click',cancelEdit);
$('contactForm').addEventListener('submit',async e=>{e.preventDefault();const result=await perform(editing?'/api/contact-edit':'/api/contacts',{id:editing,name:$('contactName').value,phone:$('contactPhone').value},editing?'Contacto actualizado.':'Contacto registrado. Asígnalo a una lista y genera su invitación.');if(result)cancelEdit();});
$('contactsList').addEventListener('click',async e=>{const b=e.target.closest('button');if(!b||posting)return;const id=b.dataset.edit||b.dataset.invite||b.dataset.unlink,c=app.contacts.find(x=>x.id===id);if(!c)return;
 if(b.dataset.edit){editing=id;$('contactName').value=c.name;$('contactPhone').value=c.phone;$('contactPhone').readOnly=c.linked;$('contactFormTitle').textContent='Editar contacto';$('saveContact').textContent='Guardar contacto';$('cancelEdit').hidden=false;$('contactName').scrollIntoView({behavior:'smooth',block:'center'});$('contactName').focus();return;}
 if(b.dataset.unlink){if(await confirmAction('Desvincular a '+c.name,'Dejará de recibir documentos en todas sus listas. Para recibirlos de nuevo deberá aceptar una nueva invitación.'))await perform('/api/unlink',{id},'Cuenta desvinculada.');return;}
 const invite=await perform('/api/invite',{id});if(!invite)return;$('inviteFor').textContent=`${c.name} · ${c.phone}`;$('inviteUrl').value=invite.url;$('inviteCommand').value=invite.command;$('inviteNotice').textContent='Generar otra invitación invalida la anterior. El número compartido en Telegram debe coincidir con el registrado.';$('inviteDialog').showModal();
});
$('closeInvite').addEventListener('click',()=>$('inviteDialog').close());
$('inviteDialog').addEventListener('close',()=>{$('inviteUrl').value='';$('inviteCommand').value='';});
$('copyInvite').addEventListener('click',async()=>{try{await navigator.clipboard.writeText($('inviteUrl').value);$('inviteNotice').textContent='Enlace copiado. Compártelo únicamente con el destinatario.';}catch{$('inviteUrl').select();$('inviteNotice').textContent='Selecciona y copia el enlace con Ctrl+C.';}});
$('credentials').addEventListener('submit',async e=>{e.preventDefault();const data={username:$('username').value.trim(),password:$('password').value};$('password').value='';await perform('/api/credentials',data,'Acceso guardado. Prueba la conexión antes de activar los horarios.');data.password='';});
$('verify').addEventListener('click',()=>perform('/api/verify',{},'Comprobando ambos perfiles…'));
$('review').addEventListener('click',()=>perform('/api/review',{},'Revisión solicitada. Las novedades se enviarán a los destinatarios asignados.'));
$('catalog').addEventListener('click',()=>perform('/api/catalog',{},'Actualizando Vista Global de ambos perfiles…'));
$('schedule').addEventListener('change',()=>perform('/api/schedule',{enabled:$('schedule').checked}));
window.addEventListener('beforeunload',e=>{if(dirty||caseDirty){e.preventDefault();e.returnValue='';}});
// MO's catalogue, client labels and document timeline, backed by the private PJF service.
let activeCase=null,caseData=null,activeBook='Principal',caseDirty=false,caseLoading=0,selectedDocument=null;
function dateKey(value){const parts=String(value||'').split('/');return parts.length===3?`${parts[2]}-${parts[1].padStart(2,'0')}-${parts[0].padStart(2,'0')}`:String(value||'');}
function renderCases(){if(!app)return;const query=$('search').value.toLocaleLowerCase('es-MX').trim(),profile=$('profileFilter').value;
 const cases=app.cases.filter(c=>(!profile||c.profiles.includes(profile))&&[c.number,c.court,c.party,c.type,c.client,c.title].join(' ').toLocaleLowerCase('es-MX').includes(query));
 $('caseSummary').textContent=`${cases.length} de ${app.cases.length} expedientes · Persona física y jurídica privada`;
 $('casesList').innerHTML=cases.length?`<div class="table-scroll"><table class="case-table"><thead><tr><th>Expediente / cliente</th><th>Órgano jurisdiccional</th><th>Documentos</th><th>Destinatarios</th><th>Acciones</th></tr></thead><tbody>${cases.map(c=>{const bundles=app.bundles.filter(b=>b.case_id===c.id),names=c.audience.effectiveIds.map(id=>app.contacts.find(p=>p.id===id)?.name).filter(Boolean);return `<tr><td data-label="Expediente"><button class="text-button" data-open-case="${escapeHtml(c.id)}">${escapeHtml(c.number)}</button><strong>${escapeHtml(c.title)}</strong><span>${escapeHtml(c.client||'Sin cliente asignado')}</span><small>${escapeHtml(c.type)}</small></td><td data-label="Órgano">${escapeHtml(c.court)}<small>${c.profiles.map(p=>escapeHtml(labels[p]||p)).join(' · ')}</small></td><td data-label="Documentos"><span class="count-bubble">${bundles.length}</span> PDF integrados</td><td data-label="Destinatarios"><strong>${c.audience.inherit?'Generales':'Lista propia'}</strong><span>${escapeHtml(names.join(', ')||'Sin destinatarios')}</span></td><td data-label="Acciones"><div class="table-actions"><button data-open-case="${escapeHtml(c.id)}">Abrir</button><button data-case="${escapeHtml(c.id)}">Destinatarios</button></div></td></tr>`;}).join('')}</tbody></table></div>`:'<div class="empty">No hay expedientes que coincidan. Usa «Actualizar catálogo» para recuperar Vista Global de ambos perfiles.</div>';
}
function renderPending(){if(!snapshot)return;const s=snapshot.status,profiles=Object.values(s.profiles||{}),known=profiles.filter(p=>p.checked),blocked=s.blocked||[];
 $('pendingCount').textContent=known.length?known.reduce((n,p)=>n+(p.pendingCount||0),0)+' registros por perfil':'Por consultar';
 $('pendingList').innerHTML=known.length?known.map(p=>`<div class="pending-row"><span>${escapeHtml(p.label)}</span><strong>${p.pendingCount||0} pendientes</strong></div>`).join('')+'<p class="hint">Resultado de la última consulta de cada perfil; un asunto puede aparecer en ambos. Las notificaciones se atienden personalmente en el portal.</p>':'<p class="hint">Aún no hay un resultado de consulta de notificaciones.</p>';
 if(blocked.length)$('pendingList').innerHTML+=`<p class="warning">No se abrió el acuerdo en ${blocked.length} registros porque no se pudo confirmar el acceso sin notificaciones pendientes.</p>`;
}
async function openCase(id){if(caseDirty&&!await confirmAction('Cambios sin guardar','Se descartarán el cliente y el nombre que todavía no guardaste.'))return;
 const c=app.cases.find(x=>x.id===id);if(!c)return;activeCase=id;caseDirty=false;caseData=null;selectedDocument=null;activeBook='Principal';const request=++caseLoading;
 $('caseTitle').textContent=c.title?`${c.number} · ${c.title}`:c.number;$('caseCourt').textContent=c.court;$('caseParty').textContent=c.party||'';
 $('caseClient').value=c.client||'';$('caseAlias').value=c.title||'';$('labelState').textContent='';$('dateFrom').value='';$('dateTo').value='';resetViewer();$('documentList').innerHTML='<p class="hint">Cargando documentos del expediente…</p>';$('documentCount').textContent='…';show('case');
 try{const r=await fetch('/api/case?id='+encodeURIComponent(id),{cache:'no-store'});const data=await r.json();if(!r.ok)throw Error(data.error||'No se pudieron cargar los documentos.');if(request!==caseLoading)return;caseData=data;if(!data.bundles.some(b=>b.book==='Principal')&&data.bundles.some(b=>b.book==='Incidental'))activeBook='Incidental';renderDocuments();}catch(e){if(request===caseLoading){$('documentList').textContent=e.message;$('documentCount').textContent='No disponible';message(e.message,true);}}
}
function resetViewer(){selectedDocument=null;$('viewer').hidden=true;$('viewerEmpty').hidden=false;clearPdf();}
function renderDocuments(){if(!caseData)return;const from=$('dateFrom').value,to=$('dateTo').value;
 document.querySelectorAll('[data-book]').forEach(b=>{b.classList.toggle('selected',b.dataset.book===activeBook);b.setAttribute('aria-pressed',String(b.dataset.book===activeBook));});
 const bundles=caseData.bundles.filter(b=>b.book===activeBook&&(!from||dateKey(b.date)>=from)&&(!to||dateKey(b.date)<=to)).sort((a,b)=>dateKey(b.date).localeCompare(dateKey(a.date))||a.id.localeCompare(b.id));
 $('documentCount').textContent=`${bundles.length} acuerdos · ${activeBook}`;
 if(selectedDocument&&!bundles.some(b=>b.id===selectedDocument))resetViewer();
 if(from&&to&&from>to){resetViewer();$('documentList').innerHTML='<p class="warning">La fecha inicial debe ser anterior o igual a la final.</p>';return;}
 const kinds={promocion:'Promoción completa',anexo:'Anexo separado',acuerdo:'Acuerdo'};
 $('documentList').innerHTML=bundles.map(b=>`<article class="document-group"><p class="eyebrow">${escapeHtml(b.book)}</p><h3>Acuerdo · ${escapeHtml(b.date)}</h3><p class="hint">Publicación: ${escapeHtml(b.published)} · ${b.pages} páginas integradas</p><button class="document-choice integrated" data-bundle="${escapeHtml(b.id)}" ${!b.available?'disabled':''}><strong>PDF integrado</strong><small>${b.promotions} promociones · ${b.annexes} anexos separados · 1 acuerdo</small></button><div class="originals">${b.originals.map((o,i)=>`<button class="document-choice" data-bundle="${escapeHtml(b.id)}" data-original="${escapeHtml(o.file)}"><strong>${escapeHtml(kinds[o.kind]||'Documento')} ${b.originals.slice(0,i+1).filter(x=>x.kind===o.kind).length}</strong><small>${o.pages} páginas · Original del portal</small></button>`).join('')}</div>${!b.available?'<p class="warning">El archivo no está disponible en el servidor.</p>':''}</article>`).join('')||'<div class="empty">No hay documentos recuperados en este cuaderno y rango de fechas.</div>';
}
function viewDocument(id,original){const b=caseData?.bundles.find(x=>x.id===id);if(!b)return;const o=original?b.originals.find(x=>x.file===original):null;if(original&&!o)return;
 const kinds={promocion:'Promoción completa',anexo:'Anexo separado',acuerdo:'Acuerdo'},title=o?kinds[o.kind]||'Documento original':'PDF integrado';
 const url='/api/document?id='+encodeURIComponent(id)+(o?'&original='+encodeURIComponent(o.file):'');selectedDocument=id;
 $('viewerTitle').textContent=title;$('viewerMeta').textContent=`${b.book} · Acuerdo ${b.date} · ${o?o.pages:b.pages} páginas`;openPdf(url);
 $('downloadDocument').href=url;$('downloadDocument').download=`Louis-Lit-${activeCase}-${b.book}-${dateKey(b.date)}-${o?o.file:id+'.pdf'}`;$('openDocument').href=url;$('viewerEmpty').hidden=true;$('viewer').hidden=false;
 document.querySelectorAll('.document-choice').forEach(button=>button.classList.toggle('selected',button.dataset.bundle===id&&(button.dataset.original||'')===(original||'')));
 if(window.innerWidth<1000)$('viewer').scrollIntoView({behavior:'smooth',block:'start'});
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-open-case]');if(b)openCase(b.dataset.openCase);const tab=e.target.closest('[data-book]');if(tab){activeBook=tab.dataset.book;resetViewer();renderDocuments();}});
$('documentList').addEventListener('click',e=>{const b=e.target.closest('[data-bundle]');if(b)viewDocument(b.dataset.bundle,b.dataset.original);});
$('caseRecipients').addEventListener('click',()=>changeScope('case:'+activeCase));
for(const id of ['dateFrom','dateTo'])$(id).addEventListener('change',renderDocuments);
$('clearDates').addEventListener('click',()=>{$('dateFrom').value='';$('dateTo').value='';renderDocuments();});
$('caseLabelForm').addEventListener('input',()=>{caseDirty=true;$('labelState').textContent='Cambios sin guardar';});
$('caseLabelForm').addEventListener('submit',async e=>{e.preventDefault();const id=activeCase,client=$('caseClient').value,title=$('caseAlias').value;const result=await perform('/api/case',{id,client,title},'Cliente y nombre guardados.');if(result&&activeCase===id){caseDirty=false;$('labelState').textContent='Guardado en el servidor';const c=app.cases.find(x=>x.id===id);$('caseTitle').textContent=c.title?`${c.number} · ${c.title}`:c.number;}});

refresh();setInterval(refresh,7000);
