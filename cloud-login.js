'use strict';
const key='EngineeringNote-cloud-bearer-v1';
const form=document.querySelector('form');
form.addEventListener('submit',async e=>{
 const input=form.querySelector('input'),value=input.value.trim();
 if(!/^[a-f0-9]{64}$/.test(value)){try{localStorage.removeItem(key)}catch{}return}
 e.preventDefault();
 const button=form.querySelector('button');button.disabled=true;
 try{
  const response=await fetch('/auth/login',{method:'POST',headers:{Authorization:'Bearer '+value},redirect:'follow'});
  if(!response.ok)throw Error(response.status===429?'잠시 후 다시 시도하세요.':'인증 키가 올바르지 않습니다.');
  localStorage.setItem(key,value);input.value='';location.replace('/');
 }catch(err){document.getElementById('login-error').textContent=err.message;button.disabled=false}
});
