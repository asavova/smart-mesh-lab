import { test,expect } from "@playwright/test";

test("move controller and plug, inspect network and choose product",async ({page})=>{
 await page.goto("/");
 await expect(page.locator("#floorInfo")).toContainText("single_storey.dxf");
 await page.locator("#example").selectOption("0");
 await page.locator("#openExample").click();
 await expect(page.locator("#health")).toContainText("1/2");
 const response=await page.request.get("/api/plan/single_storey.dxf");
 const p=await response.json(),b=p.bounds;
 const c=page.locator("#plan");
 const box=(await c.boundingBox())!;
 const scale=Math.max(3,Math.min((box.width-38)/(b.right-b.left),(box.height-38)/(b.top-b.bottom)));
 const ox=box.x+box.width/2-(b.left+b.right)/2*scale;
 const oy=box.y+box.height/2+(b.bottom+b.top)/2*scale;
 async function drag(x:number,y:number,nx:number,ny:number){
  await page.mouse.move(ox+x*scale,oy-y*scale);
  await page.mouse.down();
  await page.mouse.move(ox+nx*scale,oy-ny*scale,{steps:10});
  await page.mouse.up();
 }
 await drag(2,2,2.4,2.2);
 await expect(page.locator("#position")).toContainText("Floor 1");
 const coords=(await page.locator("#position").innerText()).match(/([\d.]+), ([\d.]+) m/)!;
 expect(Math.abs(Number(coords[1])-2.4)).toBeLessThan(.08);
 expect(Math.abs(Number(coords[2])-2.2)).toBeLessThan(.08);
 await drag(3,2,8.5,7.5);
 await expect(page.locator("#health")).toContainText("2/2");
 await page.locator("#enabled").uncheck();
 await expect(page.locator("#health")).toContainText("0/1");
 await page.locator("#enabled").check();
 await expect(page.locator("#health")).toContainText("2/2");
 await page.locator("#product").selectOption("model:fgwp-102-eu");
 await expect(page.locator("#modelDetails")).toContainText("230 V mains");
 await page.locator("#example").selectOption("1");
 await page.locator("#openExample").click();
 await expect(page.locator("#health")).toContainText("2/2");
 await expect(page.locator("#route")).toContainText("Landing repeater");
});

test("optimisation proposes a placement and applies only after confirmation",async ({page})=>{
 await page.goto("/");
 await expect(page.locator("#floorInfo")).toContainText("single_storey.dxf");
 await page.locator("#example").selectOption("0");
 await page.locator("#openExample").click();
 await expect(page.locator("#health")).toContainText("1/2");
 await page.getByRole("button",{name:"Back door plug · F1",exact:true}).click();
 page.once("dialog",async d=>{expect(d.message()).toContain("Before: 1/2");await d.dismiss()});
 await page.locator("#optimiseSelected").click();
 await expect(page.locator("#status")).toContainText("Suggestion not applied");
 await expect(page.locator("#health")).toContainText("1/2");
 page.once("dialog",async d=>{expect(d.message()).toContain("After: 2/2");await d.accept()});
 await page.locator("#optimiseSelected").click();
 await expect(page.locator("#health")).toContainText("2/2");
});

test("independent networks and traffic in the browser",async ({page})=>{
 await page.goto("/");
 await expect(page.locator("#floorInfo")).toContainText("single_storey.dxf");
 await page.locator("#example").selectOption("0");
 await page.locator("#openExample").click();
 await expect(page.locator("#health")).toContainText("1/2");
 page.once("dialog",async d=>d.accept("A0000002"));
 await page.locator("#newHome").click();
 await expect(page.locator("#home")).toHaveValue(String(0xA0000002));
 await expect(page.getByRole("button",{name:"Controller",exact:true})).toBeEnabled();
 await page.locator("#traffic").click();
 await expect(page.locator("#trafficResult")).toContainText('"offered": 10');
 await expect(page.locator("#trace")).toContainText("home_id");
 await page.getByRole("button",{name:"Gate sensor · F1",exact:true}).click();
 await page.locator("#membership").selectOption(String(0xA0000002));
 await page.locator("#applyProtocol").click();
 await expect(page.locator("#healthRows")).toContainText("A0000002");
});
