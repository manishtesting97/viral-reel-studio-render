/** Check the live Linux renderer sandbox without relying on Chrome's WebUI. */
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {readFileSync} from "node:fs";
import {networkInterfaces} from "node:os";
import {fileURLToPath} from "node:url";
import puppeteer from "puppeteer-core";

export function verifyRenderer(browser, renderer) {
  const field = (status, name) => {
    const value = status.match(new RegExp(`^${name}:[ \\t]*(.+)$`, "m"))?.[1].trim();
    assert(value, `Missing Linux process status field ${name}.`);
    return value;
  };
  assert(field(renderer, "NSpid").split(/\s+/).length > field(browser, "NSpid").split(/\s+/).length,
    "Chrome renderer has no inner PID namespace.");
  assert(field(renderer, "Seccomp") === "2" &&
    Number(field(renderer, "Seccomp_filters")) > Number(field(browser, "Seccomp_filters")),
    "Chrome renderer has no additional seccomp filter.");
}

async function main() {
  assert.deepEqual(Object.keys(networkInterfaces()), ["lo"], "Sandbox network is not loopback-only.");
  for (const name of ["GH_TOKEN", "GITHUB_TOKEN", "GITHUB_ENV", "VRS_GITHUB_PRODUCTION_TOKEN"]) {
    assert(!(name in process.env), "Unexpected GitHub environment inside render sandbox.");
  }
  const browser = await puppeteer.launch({executablePath: "/tools/vrs-chrome", pipe: true, timeout: 30000, args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]});
  try {
    const page = await browser.newPage();
    await page.goto("data:text/html,<title>Sandbox check</title>");
    assert.equal(await page.evaluate(() => document.title), "Sandbox check");
    // Exercise the same offline GSAP bundle used by the production renderer.
    const gsapPath = new URL("./node_modules/hyperframes/dist/vendor/npm/gsap@3.15.0/dist/gsap.min.js", import.meta.url);
    await page.addScriptTag({content: readFileSync(gsapPath, "utf8")});
    const motion = await page.evaluate(() => {
      const target = {x: 0};
      const tl = window.gsap.timeline({paused: true}).to(target, {x: 100, duration: 1, ease: "none"});
      tl.seek(0.4, false);
      const expected = target.x;
      tl.seek(0.9, false);
      tl.seek(0.4, false);
      const result = window.gsap.version === "3.15.0" && Math.abs(expected - 40) < 0.001 && Math.abs(target.x - expected) < 0.001;
      tl.kill();
      return result;
    });
    assert(motion, "Pinned GSAP 3.15.0 repeat seek check failed.");
    const lottiePath = new URL("./node_modules/lottie-web/build/player/lottie_light.min.js", import.meta.url);
    await page.addScriptTag({content: readFileSync(lottiePath, "utf8")});
    const vectorMotion = await page.evaluate(async () => {
      const container = document.createElement("div");
      document.body.appendChild(container);
      const data = {v:"5.12.2",w:100,h:100,fr:30,ip:0,op:60,assets:[],layers:[{
        ty:4,ind:1,nm:"Probe",ip:0,op:60,st:0,sr:1,
        ks:{o:{a:0,k:100},r:{a:0,k:0},a:{a:0,k:[0,0,0]},s:{a:0,k:[100,100,100]},
          p:{a:1,k:[{t:0,s:[20,50,0],e:[80,50,0],i:{x:.5,y:.5},o:{x:.5,y:.5}}, {t:59,s:[80,50,0]}]}},
        shapes:[{ty:"el",p:{a:0,k:[0,0]},s:{a:0,k:[20,20]}},
          {ty:"fl",c:{a:0,k:[1,.4,.1,1]},o:{a:0,k:100},r:1}]}]};
      const player = window.lottie.loadAnimation({container, renderer:"svg", loop:false, autoplay:false, animationData:data});
      try {
        await new Promise((resolve,reject) => {
          const timeout = setTimeout(() => reject(new Error("Lottie DOMLoaded timeout")),10000);
          player.addEventListener("DOMLoaded", () => {clearTimeout(timeout);resolve();});
          player.addEventListener("data_failed", () => {clearTimeout(timeout);reject(new Error("Lottie data failed"));});
        });
        const state = frame => {player.goToAndStop(frame,true);return container.innerHTML;};
        const a = state(12), b = state(48), again = state(12);
        return window.lottie.version === "5.12.2" && a.includes("<svg") && a !== b && a === again;
      } finally {player.destroy();container.remove();}
    });
    assert(vectorMotion, "Pinned Lottie vector repeat seek check failed.");
    // Synthetic, offline WebGL/PMREM and absolute animation seek acceptance.
    const threePath = new URL("./node_modules/three/build/three.module.min.js", import.meta.url);
    const threeURL = "data:text/javascript;base64," + readFileSync(threePath).toString("base64");
    const threeMotion = await page.evaluate(async (url) => {
      const T = await import(url);
      const renderer = new T.WebGLRenderer({antialias: false});
      renderer.setSize(64, 64, false);
      const scene = new T.Scene(), studio = new T.Scene();
      const camera = new T.PerspectiveCamera(45, 1, .1, 20);
      camera.position.z = 4;
      const geometry = new T.BoxGeometry();
      const material = new T.MeshStandardMaterial({color: 0xcc8844, metalness: .6, roughness: .3});
      const mesh = new T.Mesh(geometry, material); scene.add(mesh);
      const panelMaterial = new T.MeshBasicMaterial({color: new T.Color(4, 4, 4), side: T.DoubleSide});
      const panel = new T.Mesh(geometry, panelMaterial); panel.position.z = -3; studio.add(panel);
      const pmrem = new T.PMREMGenerator(renderer);
      let environment;
      try {
        environment = pmrem.fromScene(studio, .04, .1, 20);
        scene.environment = environment.texture;
        const mixer = new T.AnimationMixer(mesh);
        const clip = new T.AnimationClip('probe', 1, [new T.NumberKeyframeTrack('.position[x]', [0, 1], [0, 1])]);
        mixer.clipAction(clip).play();
        mixer.setTime(.25); const first = mesh.position.x;
        mixer.setTime(.75); const later = mesh.position.x;
        mixer.setTime(.25);
        renderer.render(scene, camera);
        const ok = T.REVISION === '170' && renderer.capabilities.isWebGL2 && environment.width > 0 &&
          Math.abs(first - .25) < .001 && Math.abs(later - .75) < .001 && Math.abs(mesh.position.x - first) < .001;
        mixer.stopAllAction(); mixer.uncacheRoot(mesh);
        return ok;
      } finally {
        scene.environment = null; environment?.dispose(); pmrem.dispose();
        geometry.dispose(); material.dispose(); panelMaterial.dispose(); renderer.dispose();
      }
    }, threeURL);
    assert(threeMotion, "Three.js WebGL2, PMREM or AnimationMixer repeat seek check failed.");
    const session = await browser.target().createCDPSession();
    const {processInfo} = await session.send("SystemInfo.getProcessInfo");
    const browserPid = browser.process().pid;
    assert(processInfo.some(({type, id}) => type === "browser" && id === browserPid),
      "DevTools and procfs disagree on Chrome's process ID.");
    const renderers = processInfo.filter(({type}) => type === "renderer");
    assert(renderers.length > 0, "Chrome did not report a live renderer.");
    const browserStatus = readFileSync(`/proc/${browserPid}/status`, "utf8");
    for (const {id} of renderers) {
      assert(Number.isSafeInteger(id) && id > 0, "Invalid Chrome renderer PID.");
      verifyRenderer(browserStatus, readFileSync(`/proc/${id}/status`, "utf8"));
    }
  } finally {
    await browser.close();
  }
  execFileSync("/tools/ffmpeg", ["-version"]);
  console.log("Loopback-only network, clean environment, Chrome renderer PID namespace and extra seccomp filter and GSAP 3.15.0 and Lottie 5.12.2 repeat seeking, WebGL2, PMREM and AnimationMixer verified.");
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  await main();
}
