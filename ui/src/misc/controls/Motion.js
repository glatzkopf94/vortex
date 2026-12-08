import React from 'react';
import Typography from '@mui/material/Typography';
import TextField from '@mui/material/TextField';
import MenuItem from '@mui/material/MenuItem';
import Button from '@mui/material/Button';
import Grid from '@mui/material/Grid';
import Select from '../Select';
import Checkbox from '../Checkbox';

export default function VortexMotionSettings({api,channel}) {
    const {useState,useEffect,useRef,createElement:h}=React;
    const [form,setForm]=useState(null);
    const [busy,setBusy]=useState(false);
    const [notice,setNotice]=useState('');
    const [status,setStatus]=useState('');
    const revision=useRef(0);
    const generation=useRef(0);
    const [test,setTest]=useState(null);
    const [savedKey,setSavedKey]=useState('');
    const keyOf=f=>JSON.stringify([f.mode,f.mode==='uid'?f.uid:f.url,f.user]);
    const accept=r=>{setSavedKey(r.hasPassword?keyOf(r):'');setForm({...r,password:''});};
    async function call(action,values={}) {
        const [result,error]=await api._call(api.api._call,'POST','/v3/timelapse/action',{
            headers:{'Content-Type':'application/json'},body:JSON.stringify({action,channel,...values})
        });
        if(error) {
            let msg=error;
            for(let i=0;i<4 && msg && typeof msg==='object';i++) msg=msg.message || msg.detail;
            throw new Error(typeof msg==='string'?msg:'Bewegungseinstellungen konnten nicht geladen werden (HTTP '+(error.code || '?')+').');
        }
        if(!result || (action.startsWith('motion_probe')?!result.state:typeof result.enabled!=='boolean')) throw new Error('Ungültige Antwort vom Bewegungsdienst.');
        return result;
    }
    useEffect(()=>{
        let alive=true,timer,initial=true;
        async function refresh(){
            const before=revision.current;
            try {
                const r=await call('motion_get');
                if(!alive || revision.current!==before)return;
                if(initial){accept(r);initial=false;}
                setStatus(r.status || '');
            } catch(e){if(alive && revision.current===before)setStatus(e.message);}
            finally {if(alive)timer=setTimeout(refresh,15000);}
        }
        refresh();
        return ()=>{alive=false;generation.current++;clearTimeout(timer);};
    },[api,channel]);
    const set=(key,value)=>{generation.current++;setForm({...form,[key]:value});setTest(null);setNotice('');setStatus('');};
    const probe=async()=>{
        const id=++generation.current;
        setTest({state:'running',message:'Anmeldung wird geprüft …'});
        try {
            let r=await call('motion_probe',form);
            while(r.state==='running' && id===generation.current){
                await new Promise(resolve=>setTimeout(resolve,1000));
                if(id!==generation.current)return;
                r=await call('motion_probe_status',{token:r.token});
            }
            if(id===generation.current)setTest(r);
        } catch(e){if(id===generation.current)setTest({state:'error',message:e.message});}
    };
    const save=async()=>{
        revision.current++;
        setBusy(true);
        try {
            const r=await call('motion_save',form);
            accept(r);setStatus(r.status || '');setNotice('Bewegungseinstellungen gespeichert.');
        } catch(e){setNotice(e.message);}
        finally {revision.current++;setBusy(false);}
    };
    const field=(key,label,type='text')=>h(TextField,{
        label,value:form[key] || '',type,variant:'outlined',fullWidth:true,disabled:busy || form.linked,
        autoComplete:type==='password'?'new-password':'off',
        onChange:e=>set(key,e.target.value),
        ...(type==='password'?{placeholder:keyOf(form)===savedKey?'********':'',InputLabelProps:{shrink:true},helperText:form.linked?'Aus den gespeicherten Kanalzugangsdaten.':(keyOf(form)===savedKey?'Passwort gespeichert. Zum Ersetzen neu eingeben.':'')}:{})
    });
    const row=(id,child,md=12)=>h(Grid,{key:id,item:true,xs:12,md},child);
    const items=[row('heading',h(Typography,{variant:'h3'},'Bewegungserkennung'))];
    if(form){
        items.push(row('enable',h(Checkbox,{label:'Kameraereignisse im DVR verwenden',checked:form.enabled,disabled:busy,onChange:e=>set('enabled',e.target.checked)})));
        if(form.enabled){
            items.push(row('mode',h(Select,{label:'Verbindung zur Kamera',value:form.mode,disabled:busy || form.linked,onChange:e=>set('mode',e.target.value)},
                h(MenuItem,{value:'onvif'},'ONVIF'),h(MenuItem,{value:'uid'},'Reolink UID'))));
            if(form.linked)items.push(row('source',h(Typography,{variant:'caption'},'Reolink-UID-Quelle dieses Kanals · Zugangsdaten automatisch übernommen.')));
            items.push(form.mode==='uid'?row('uid',field('uid','Kamera-UID')):row('url',field('url','ONVIF-Geräte-URL','url')));
            items.push(row('user',field('user','Benutzername'),6),row('password',field('password','Passwort','password'),6));
            const running=test?.state==='running';
            items.push(row('test',h(Button,{type:'button',variant:'outlined',color:'primary',disabled:busy||running,onClick:probe},running?'Anmeldung wird geprüft …':'Anmeldung prüfen')));
            if(!test && status)items.push(row('current-state',h(Typography,{variant:'caption',role:'status'},status)));
            if(test)items.push(row('test-result',h(Typography,{variant:'body2',role:'status',sx:{color:({ok:'success.light',error:'error.light',partial:'warning.light'})[test.state]}},test.message)));
        }
        items.push(row('save',h(Button,{type:'button',fullWidth:true,variant:'outlined',color:'primary',disabled:busy,onClick:save},'Bewegungseinstellungen speichern')));
    }
    if(notice || (!form && status)) items.push(row('state',h(Typography,{variant:'caption',role:'status'},notice || status)));
    return h(Grid,{container:true,spacing:2},items);
}
