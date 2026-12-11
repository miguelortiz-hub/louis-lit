'use strict';
// The PDF and all rendering dependencies stay on the user's own server.
let pdfModule,loadingTask,pdfDocument,pageRender,documentGeneration=0,pageGeneration=0,currentPage=1;
const pv=id=>document.getElementById(id);
async function clearPdf(){const generation=++documentGeneration;pageGeneration++;if(pageRender){pageRender.cancel();pageRender=null;}pdfDocument=null;currentPage=1;pv('pdfCanvas').hidden=true;pv('pdfPrev').disabled=true;pv('pdfNext').disabled=true;pv('pdfPage').textContent='';if(loadingTask){const task=loadingTask;loadingTask=null;try{await task.destroy();}catch{}}return generation;}
async function openPdf(url){const generation=await clearPdf();if(generation!==documentGeneration)return;pv('pdfStatus').textContent='Cargando documento…';
 try{
  pdfModule??=import('/pdfjs/pdf.mjs');const lib=await pdfModule;if(generation!==documentGeneration)return;
  lib.GlobalWorkerOptions.workerSrc='/pdfjs/pdf.worker.mjs';
  lib.GlobalWorkerOptions.rendererSrc='/pdfjs/pdf.renderer.mjs';
  loadingTask=lib.getDocument({url,cMapUrl:'/pdfjs/cmaps/',cMapPacked:true,standardFontDataUrl:'/pdfjs/standard_fonts/',wasmUrl:'/pdfjs/wasm/',isEvalSupported:false,disableFontFace:true,useSystemFonts:false,enableXfa:false,disableAutoFetch:true});
  const doc=await loadingTask.promise;if(generation!==documentGeneration)return;pdfDocument=doc;await drawPdfPage();
 }catch(e){if(generation===documentGeneration){pv('pdfStatus').textContent='No se pudo mostrar el PDF. Puedes descargar el original con el enlace de arriba.';pv('pdfCanvas').hidden=true;}}
}
async function drawPdfPage(){if(!pdfDocument)return;const generation=++pageGeneration,doc=pdfDocument,pageNumber=currentPage;
 pv('pdfPrev').disabled=true;pv('pdfNext').disabled=true;pv('pdfStatus').textContent='Preparando página…';
 try{if(pageRender){pageRender.cancel();try{await pageRender.promise;}catch{}pageRender=null;}
  const page=await doc.getPage(pageNumber);if(generation!==pageGeneration)return;
  const canvas=pv('pdfCanvas'),width=Math.max(260,pv('pdfSurface').clientWidth-20),base=page.getViewport({scale:1});
  const pixelRatio=Math.min(window.devicePixelRatio||1,2),scale=Math.min(width/base.width,1.5)*pixelRatio,viewport=page.getViewport({scale});
  canvas.width=Math.floor(viewport.width);canvas.height=Math.floor(viewport.height);canvas.hidden=false;
  pageRender=page.render({canvasContext:canvas.getContext('2d'),viewport});await pageRender.promise;
  if(generation!==pageGeneration)return;pageRender=null;pv('pdfPage').textContent=`Página ${pageNumber} de ${doc.numPages}`;pv('pdfStatus').textContent='';
  pv('pdfPrev').disabled=pageNumber<=1;pv('pdfNext').disabled=pageNumber>=doc.numPages;
 }catch(e){if(generation===pageGeneration){pv('pdfStatus').textContent='No se pudo dibujar esta página. Descarga el PDF original para consultarlo.';pv('pdfPrev').disabled=currentPage<=1;pv('pdfNext').disabled=!pdfDocument||currentPage>=pdfDocument.numPages;}}
}
pv('pdfPrev').addEventListener('click',()=>{if(pdfDocument&&currentPage>1){currentPage--;drawPdfPage();}});
pv('pdfNext').addEventListener('click',()=>{if(pdfDocument&&currentPage<pdfDocument.numPages){currentPage++;drawPdfPage();}});
