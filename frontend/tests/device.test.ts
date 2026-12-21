import {expect,test} from 'vitest'
import {parseCSV} from '../src/devices'
import {context,list} from '../src/core'
test('CSV with quoted cells and booleans',()=>{
 expect(parseCSV('name,host,os,site,enabled,ping_enabled\nlab,router.invalid,IOS,"a,b",true,false')[0]).toMatchObject({site:'a,b',port:22,ping_enabled:false,enabled:true})
})
test('no credentials in CSV',()=>expect(()=>parseCSV('name,host,os,password\na,b,IOS,z')).toThrow())
test('platform contexts',()=>{
 expect(['IOS-XE','FortiOS','PAN-OS','ASA'].map(context)).toEqual(['VRF','VDOM','VSYS','Context'])
 expect(list('blue, red, ')).toEqual(['blue','red'])
})
test('address groups listed for confirmation',async()=>{
 const {recipients}=await import('../src/groups')
 expect(recipients([{id:'1',name:'Ops',addresses:['a@example.invalid','b@example.invalid']},{id:'2',name:'Skip',addresses:[]}],['1'])).toBe('Ops · a@example.invalid, b@example.invalid')
})
