const {chromium}=require(process.env.PULSE_PLAYWRIGHT || 'playwright-core')
const {resolve}=require('node:path')
const {pathToFileURL}=require('node:url')
const fs=require('node:fs')
const assert=require('node:assert/strict')

async function record(){
  const dir=resolve('docs/media')
  fs.mkdirSync(dir,{recursive:true})
  const size={width:1366,height:850}
  const browser=await chromium.launch({headless:true})
  try{
    const ctx=await browser.newContext({viewport:size,recordVideo:{dir,size},offline:true})
    const page=await ctx.newPage()
    const video=page.video()
    await page.goto(pathToFileURL(resolve('Pulse.html')).href)
    const pause=ms=>page.waitForTimeout(ms)
    const caption=async text=>{
      await page.evaluate(text=>{
        let note=document.getElementById('demo-caption')
        if(!note){
          note=document.createElement('div')
          note.id='demo-caption'
          note.style.cssText='position:fixed;bottom:16px;left:50%;transform:translateX(-50%);background:#102e38;color:white;padding:13px 23px;border-radius:10px;font:600 19px system-ui;white-space:nowrap;z-index:10'
          document.body.append(note)
        }
        note.textContent=text
      },text)
    }
    const focus=loc=>loc.evaluate(e=>e.scrollIntoView({block:'center',behavior:'smooth'}))
    assert.match(await page.locator('#total').innerText(),/11 incidents/)
    await page.screenshot({path:resolve(dir,'dashboard.png')})
    await caption('Pulse flagged 11 historical incidents. The estimated gap is relative to a rolling baseline.')
    await pause(3800)
    await caption('Change the recovery assumption to explore a separate simulated payment scenario.')
    const slider=page.getByRole('slider')
    await slider.focus()
    for(let i=0;i<25;i++){await slider.press('ArrowRight');await pause(50)}
    await pause(2000)
    const incident=page.getByRole('button',{name:/2020-12-20/})
    await focus(incident)
    await pause(850)
    await incident.click()
    await focus(page.getByText('Ranked hypotheses'))
    await caption('December 20  ·  Revenue was $6,322.14 below the expected value.')
    await pause(3700)
    assert.match(await page.locator('#detail').innerText(),/6,322.14/)
    await caption('Payment activity fell. Check the form and tracking before attributing a cause.')
    await pause(3600)
    await focus(page.getByPlaceholder('Reviewer'))
    await pause(800)
    await caption('A reviewer can approve an investigation. Pulse never executes a remediation.')
    await page.getByPlaceholder('Reviewer').pressSequentially('Demo reviewer',{delay:65})
    await page.getByPlaceholder('Reason or evidence').pressSequentially('Check payment form and tracking.',{delay:45})
    await pause(900)
    await page.getByRole('button',{name:'Record approval'}).click()
    await page.getByPlaceholder('Before').waitFor()
    await focus(page.getByPlaceholder('Before'))
    await caption('The decision is recorded. Measuring an outcome requires comparable before and after data.')
    await pause(4500)
    await ctx.close()
    await video.saveAs(resolve(dir,'pulse-demo.webm'))
    await video.delete()
    const check=await browser.newPage()
    await check.goto(pathToFileURL(resolve(dir,'pulse-demo.webm')).href)
    await check.waitForFunction(()=>document.querySelector('video')?.readyState>=2)
    console.log('Recording decoded',await check.locator('video').evaluate(v=>[v.videoWidth,v.videoHeight,v.duration]))
  }finally{await browser.close()}
}
record().catch(e=>{console.error(e);process.exitCode=1})
