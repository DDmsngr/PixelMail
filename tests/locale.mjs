import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const code=fs.readFileSync(new URL('../pixelmail/i18n.js',import.meta.url),'utf8');
for(const [langs,stored,expected] of [
 [['es-ES','en'],'auto','es'],[['ru-RU'],'de','de'],[['fr-FR','en-US'],'auto','en'],[['ja-JP'],'auto','en'],[['de-DE'],'ru','ru']
]){
 const sandbox={navigator:{languages:langs},localStorage:{getItem:()=>stored}};
 vm.runInNewContext(code,sandbox);
 assert.equal(sandbox.PixelI18n.lang,expected);
 assert.equal(sandbox.PixelI18n.t('PixelMail'),'PixelMail');
 assert.notEqual(sandbox.PixelI18n.t('Папка'),undefined);
}
console.log('5 locale cases passed');
