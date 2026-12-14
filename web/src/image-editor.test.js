import test from 'node:test'
import assert from 'node:assert/strict'
import {normalizedPoint,regionForStroke} from './image-editor.js'
test('pointer coordinates follow the rendered image after zoom or scroll',()=>{
 assert.deepEqual(normalizedPoint({clientX:350,clientY:250},{left:100,top:50,width:500,height:400}),{x:.5,y:.5})
 assert.deepEqual(normalizedPoint({clientX:-2,clientY:500},{left:0,top:0,width:100,height:100}),{x:0,y:1})
})
test('brush region includes its true radius on a landscape image and stays inside edges',()=>{
 assert.deepEqual(regionForStroke({size:.1,points:[{x:.5,y:.5}]},200,100),{x:.475,y:.45,right:.525,bottom:.55})
 assert.deepEqual(regionForStroke({size:.1,points:[{x:0,y:0},{x:1,y:1}]},200,100),{x:0,y:0,right:1,bottom:1})
})
