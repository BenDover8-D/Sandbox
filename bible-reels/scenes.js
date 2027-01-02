// Фоны карточек: нарисованы кодом, поэтому весят ничего и работают офлайн.
// У каждой сцены внизу тёмный передний план: на нём лежат белые подписи.
const star = (n, seed) => Array.from({ length: n }, (_, i) => {
  const x = (i * 97 + seed * 41) % 400, y = (i * i * 53 + seed * 29) % 460;
  return `<circle cx="${x}" cy="${y}" r="${[0.9, 1.3, 2][i % 3]}" opacity="${[0.5, 0.8, 1][i % 3]}"/>`;
}).join('');
const ears = Array.from({ length: 27 }, (_, i) => {
  const x = i * 16 - 6, y = 590 + (i * 37) % 46, l = (i % 2 ? 7 : -5);
  return `<path d="M${x} 800Q${x} ${y + 80} ${x + l} ${y}" stroke="#a8622c" stroke-width="3" fill="none"/><ellipse cx="${x + l}" cy="${y}" rx="5.5" ry="21" fill="#f2b950" transform="rotate(${l * 2} ${x + l} ${y})"/><path d="M${x + l} ${y - 19}q5 18 0 38" stroke="#c98532" stroke-width="2" fill="none"/>`;
}).join('');
const tower = (x, y, w, h, c, s) =>
  `<path d="M${x} ${y}h${w}v${h}h-${w}z" fill="${c}"/><path d="M${x + w * .62} ${y}h${w * .38}v${h}h-${w * .38}z" fill="${s}"/><path d="M${x - 4} ${y}v-14h${w / 4}v7h${w / 8}v-7h${w / 4}v7h${w / 8}v-7h${w / 4 + 8}v14z" fill="${c}"/><path d="M${x + w * .25} ${y + 26}q${w * .1}-14 ${w * .2} 0v20h-${w * .2}z" fill="#ffd9a0"/>`;

const SCENES = {
  sea: { ink: '#fff', sky: ['#174a86', '#3f7fb4'], art: `
    <path d="M0 520Q100 500 200 516T400 508V800H0z" fill="#2c6ba3"/>
    <path d="M196 410q-4 66-62 104 42 8 62 4z" fill="#f6ead6"/><path d="M204 396q50 50 58 118-34 8-58 4z" fill="#e2574a"/><path d="M204 396q22 56 20 122h-20z" fill="#b93c34"/>
    <path d="M200 384v146" stroke="#4a2a22" stroke-width="5"/><path d="M112 526q88 18 176 0-18 44-52 46h-76q-34-4-48-46z" fill="#7b4630"/><path d="M112 526q88 18 176 0l-5 11q-84 16-166 0z" fill="#b87547"/>
    <path d="M0 566q50-22 100 0t100 0 100 0 100 0V800H0z" fill="#1e5a91"/><path d="M0 566q50-22 100 0t100 0 100 0 100 0" stroke="#a9d3ea" stroke-width="3" fill="none"/>
    <path d="M-50 626q50-22 100 0t100 0 100 0 100 0 100 0V800H-50z" fill="#15477a"/><path d="M-50 626q50-22 100 0t100 0 100 0 100 0 100 0" stroke="#6fa9d2" stroke-width="2.5" fill="none"/>
    <path d="M0 694q50-20 100 0t100 0 100 0 100 0V800H0z" fill="#0e3560"/>` },
  field: { ink: '#3a1526', sky: ['#f2a79c', '#fbd3bd'], art: `
    <circle cx="290" cy="500" r="52" fill="#fff0d9"/><path d="M0 560q110-60 220-22t180-14V800H0z" fill="#c9788a"/><path d="M0 600q120-44 230-14t170-10V800H0z" fill="#dd9346"/>
    ${ears}<path d="M0 712q100-22 210-6t190-8V800H0z" fill="#6b3324"/><path d="M0 690q100-22 210-6t190-8V760H0z" fill="#6b3324" opacity=".75"/>` },
  mount: { ink: '#fff', sky: ['#135c57', '#4f9a8b'], art: `
    <path d="M0 560l60-70 40 30 70-110 46 62 50-44 66 84 68-50V800H0z" fill="#7dbba9"/><path d="M170 410l46 62-22 20-14 90-44-60z" fill="#a9d6c6"/>
    <path d="M0 620l48-62 40 10 34-44 52 70 60-84 24 18 40-26 52 92 50-30V800H0z" fill="#d9a05c"/><path d="M234 510l24 18 40-26-18 54-36 8-30 60z" fill="#f3c98b"/><path d="M122 524l52 70-30 6-34 50-20-82z" fill="#f3c98b"/>
    <path d="M0 668l70-46 50 34 70-50 64 54 66-40 80 56V800H0z" fill="#8d4a3a"/><path d="M190 606l64 54-40 2-46 40z" fill="#b9684d"/>
    <path d="M0 716l90-30 110 20 90-26 110 34V800H0z" fill="#0e3b3a"/>` },
  stars: { ink: '#fff', sky: ['#231d5c', '#5a4a9f'], art: `
    <g fill="#fff">${star(70, 3)}</g><path d="M316 436l5 38 30 6-30 6-5 62-5-62-30-6 30-6z" fill="#fff2c8"/>
    <path d="M0 590q90-66 190-28t210-26V800H0z" fill="#4a3c8a"/><path d="M0 646q120-60 230-18t170-22V800H0z" fill="#352a6c"/>
    <path d="M70 640l34-34 34 34v30H70z" fill="#1d1747"/><path d="M104 606l34 34v30h-34z" fill="#140f35"/><path d="M90 650h13v20H90z" fill="#ffc873"/>
    <path d="M0 696q110-42 220-16t180-14V800H0z" fill="#17123c"/>` },
  desert: { ink: '#123238', sky: ['#7cc8c9', '#cfeae0'], art: `
    <circle cx="96" cy="496" r="40" fill="#fff8e2"/><path d="M0 572q100-64 200-30t200-20V800H0z" fill="#efb878"/><path d="M200 542q70 20 200-20v60q-120 24-200-40z" fill="#d99457"/>
    <path d="M0 640q130-80 240-26t160-18V800H0z" fill="#e09a5a"/><path d="M152 592q50-2 88 22 90 40 160 4v70q-160 10-248-96z" fill="#b96d43"/>
    <path d="M322 640q-6-60 2-104" stroke="#5d3a2a" stroke-width="8" fill="none"/><path d="M324 538q-46-24-62 12 34-12 62-12zq44-28 64 6-34-8-64-6zq-34-46-58-30 36 4 58 30zq30-46 54-34-32 8-54 34z" fill="#2c6b56"/>
    <path d="M0 706q120-50 230-18t170-20V800H0z" fill="#6e3a2c"/>` },
  tree: { ink: '#14302a', sky: ['#a5d3e8', '#e4f2e4'], art: `
    <path d="M0 596q120-50 230-18t170-16V800H0z" fill="#8fbf7a"/><path d="M0 634q120-40 230-12t170-12V800H0z" fill="#5f9a5c"/>
    <path d="M196 664q12-70-34-120l12-8q24 26 30 50 4-46 34-66l10 8q-30 40-24 84 4 34 14 52z" fill="#6a4532"/>
    <g fill="#3d7a52"><circle cx="132" cy="506" r="48"/><circle cx="268" cy="500" r="52"/><circle cx="200" cy="470" r="60"/></g><g fill="#62a268"><circle cx="118" cy="490" r="28"/><circle cx="186" cy="446" r="36"/><circle cx="256" cy="476" r="32"/></g>
    <g fill="#d8483c"><circle cx="150" cy="520" r="6"/><circle cx="222" cy="496" r="6"/><circle cx="284" cy="520" r="6"/><circle cx="196" cy="516" r="6"/><circle cx="246" cy="452" r="6"/></g>
    <path d="M0 692q110-34 220-10t180-14V800H0z" fill="#1f4a3a"/>` },
  city: { ink: '#fff', sky: ['#4b2f6e', '#b85f78'], art: `
    <path d="M0 560q100-40 200-20t200-26V800H0z" fill="#8a4a70"/>
    ${tower(60, 500, 62, 150, '#e8a27c', '#c0705f')}${tower(262, 484, 70, 160, '#e8a27c', '#c0705f')}<path d="M150 530q46-76 92 0z" fill="#f4c37d"/><path d="M196 492q34 4 46 38h-46z" fill="#d1905a"/><path d="M150 530h92v110h-92z" fill="#d98a6d"/><path d="M206 530h36v110h-36z" fill="#b5655a"/>
    <path d="M0 596h400v110H0z" fill="#a85a5e"/><path d="M0 596v-16h22v16h22v-16h22v16h22v-16h22v16h22v-16h22v16h22v-16h22v16h22v-16h22v16h22v-16h22v16h22v-16h22v16h22v-16h22v16h22v-16h22v16z" fill="#a85a5e"/>
    <path d="M172 700v-50q24-34 48 0v50z" fill="#ffd9a0"/><path d="M0 696q110-26 220-8t180-10V800H0z" fill="#371f46"/>` },
  lamp: { ink: '#fff', sky: ['#7d1f28', '#b23c34'], art: `
    <circle cx="200" cy="500" r="150" fill="#cf5a3e"/><circle cx="200" cy="500" r="98" fill="#e98a4c"/><circle cx="200" cy="500" r="56" fill="#f9c873"/>
    <path d="M200 436q34 44 24 74-8 22-24 22t-24-22q-8-30 24-74z" fill="#fff6dc"/><path d="M200 478q14 22 9 38-4 10-9 10t-9-10q-5-16 9-38z" fill="#f2a341"/>
    <path d="M110 546q90-28 180 0 30-4 44-22-4 52-58 70-36 22-76 22t-76-22q-22-12-14-48z" fill="#9c5a34"/><path d="M110 546q90-28 180 0-90 22-180 0z" fill="#5c2f22"/><path d="M134 576q66 24 132 0-26 30-66 30t-66-30z" fill="#c98250"/>
    <path d="M170 612h60l16 40h-92z" fill="#7a4128"/><path d="M0 650h400v150H0z" fill="#45141d"/><path d="M0 650h400v9H0z" fill="#7a2a2c"/>` },
};

let uid = 0;
export const ink = name => SCENES[name].ink;
export function scene(name, box = '0 0 400 800') {
  const { sky, art } = SCENES[name], id = 'g' + uid++;
  return `<svg class="art" viewBox="${box}" preserveAspectRatio="xMidYMax slice" aria-hidden="true"><defs><linearGradient id="${id}" x2="0" y2="1"><stop stop-color="${sky[0]}"/><stop offset=".72" stop-color="${sky[1]}"/></linearGradient></defs><rect y="-800" width="400" height="801" fill="${sky[0]}"/><rect width="400" height="800" fill="url(#${id})"/>${art}</svg>`;
}
