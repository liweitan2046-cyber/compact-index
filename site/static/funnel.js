// Funnel events (zero-cost, same-origin beacons counted by path in Cloudflare zone analytics).
(function(){try{
 var sent={};
 function track(name,detail){
   var key=name+JSON.stringify(detail||{});
   if(sent[key])return; sent[key]=1;
   window.dataLayer=window.dataLayer||[];
   window.dataLayer.push(Object.assign({event:name},detail||{}));
   try{ if(window.fetch) fetch('/__funnel/'+encodeURIComponent(name),{method:'GET',mode:'no-cors',cache:'no-store',keepalive:true}).catch(function(){}); }catch(e){}
 }
 window.ciTrack=track;
 if(location.pathname==='/pricing/')track('pricing_view');
 document.addEventListener('click',function(e){
   var a=e.target.closest&&e.target.closest('a[href*="creem.io"]');
   if(a)track('creem_checkout_click',{href:a.href});
   var p=e.target.closest&&e.target.closest('a[href^="/pricing/"],a[href="/pricing"]');
   if(p)track('pricing_click',{from:location.pathname});
 },true);
 document.querySelectorAll('[data-checker-result]').forEach(function(el){
   new MutationObserver(function(){
     var t=el.getAttribute('data-result-type');
     if(t&&t!=='idle'&&!el.hidden)track('checker_result',{result:t,page:location.pathname});
   }).observe(el,{attributes:true,attributeFilter:['data-result-type','hidden']});
 });
}catch(e){}})();
