import type { ReactNode } from 'react'
import { DRAWING_STYLES } from '../../lib/drawingStyles'
import type { DrawingStyleId } from '../../lib/drawingStyles'
import type { TraitSelection } from '../../lib/traits'

/**
 * Lo que se pone encima de la muestra, en px de la muestra (1024 x 1024).
 * Las dos muestras son la misma persona en la misma pose, así que cada
 * dibujo sirve para los dos estilos. El relleno blanco tapa el pelo de abajo.
 */
const COAT = (
  <>
    <path d="M345 688L290 712L268 868L340 880L306 922L512 1024Z" />
    <path d="M690 688L745 712L767 868L695 880L729 922L512 1024Z" />
  </>
)

const SHIRT_COLLAR = (
  <>
    <path d="M345 684L300 712L420 860L518 790Z" />
    <path d="M690 684L735 712L615 860L518 790Z" />
  </>
)

const LAYERS: Record<string, ReactNode> = {
  chef: (
    <>
      <path d="M318 60C200 40 190-110 312-122C330-215 452-232 512-172C572-232 700-215 716-122C836-110 826 40 706 60Z" />
      <path d="M296 50Q512 8 728 50L738 190Q512 142 286 190Z" />
      <path d="M392 20C384-20 380-50 366-84M512 8V-70M632 20C640-20 644-50 658-84" fill="none" />
      <path d="M352 690L300 712L430 905L524 838L618 905L748 712L692 690Q640 832 524 834Q400 830 352 690Z" />
      <path d="M524 838V1024" fill="none" />
      <circle cx="470" cy="945" r="11" />
      <circle cx="578" cy="945" r="11" />
    </>
  ),
  medico: (
    <>
      {COAT}
      <g fill="none">
        <path d="M356 676C340 800 400 850 440 905M680 676C700 780 690 830 668 884" strokeWidth="22" />
        <path d="M356 676C340 800 400 850 440 905M680 676C700 780 690 830 668 884" stroke="#fff" strokeWidth="14" />
        <path d="M440 905C400 925 402 960 412 980M440 905C482 915 484 955 474 980" />
      </g>
      <circle cx="660" cy="916" r="34" />
      <circle cx="660" cy="916" r="20" />
    </>
  ),
  astronauta: (
    <>
      <path d="M264 740C40 600 40-90 512-90C984-90 984 600 760 740" fill="none" />
      <path d="M176 330C176 160 250 40 370-8M820 470C812 520 796 560 772 598" fill="none" />
      <path d="M262 708Q512 830 762 708L784 776Q512 912 240 776Z" />
      <path d="M430 910H594V1000H430Z" />
      <circle cx="470" cy="955" r="14" />
      <path d="M510 940H566M510 970H566" fill="none" />
    </>
  ),
  musico: (
    <>
      <g fill="none">
        <path d="M290 330C230-90 796-90 742 330" strokeWidth="42" />
        <path d="M290 330C230-90 796-90 742 330" stroke="#fff" strokeWidth="34" />
      </g>
      <rect x="240" y="292" width="84" height="186" rx="38" />
      <rect x="708" y="292" width="84" height="186" rx="38" />
      <path d="M484 978V894L566 876V960" fill="none" />
      <ellipse cx="466" cy="978" rx="19" ry="14" />
      <ellipse cx="548" cy="960" rx="19" ry="14" />
    </>
  ),
  piloto: (
    <>
      <path d="M292 100C180 50 250-70 400-110Q512-150 624-110C774-70 844 50 734 100Z" />
      <path d="M296 96Q512 40 730 96L738 176Q512 122 288 176Z" />
      <path d="M288 176Q512 122 738 176Q716 250 512 226Q310 250 288 176Z" />
      <path d="M484-10C440-40 400-40 372-26C400 6 444 20 484 16M540-10C584-40 624-40 652-26C624 6 580 20 540 16" />
      <circle cx="512" cy="4" r="30" />
      {SHIRT_COLLAR}
      <path d="M494 806H542L552 846L576 1024H460L484 846Z" />
      <path d="M484 846H552" fill="none" />
    </>
  ),
  bombero: (
    <>
      <path d="M286 130C280-90 400-170 512-170C624-170 744-90 740 130Z" />
      <path d="M512-170V-60M400-140C362-70 350 0 350 70M624-140C662-70 674 0 674 70" fill="none" />
      <path d="M206 150Q512 20 820 150Q808 214 742 196Q512 128 284 196Q218 214 206 150Z" />
      <path d="M452-60H572V30Q564 72 512 92Q460 72 452 30Z" />
      <path d="M345 684L292 706L330 830L518 850L706 830L744 706L690 684Q640 800 518 800Q396 800 345 684Z" />
      <path d="M518 850V1024M140 900Q518 960 896 900M140 940Q518 1000 896 940" fill="none" />
    </>
  ),
  cientifico: (
    <>
      {SHIRT_COLLAR}
      {COAT}
      <path d="M664 1010V930H770V1010" />
      <path d="M690 930V896H706V930M724 930V884H740V930" />
    </>
  ),
  artista: (
    <>
      <path d="M284 176C130 60 260-120 540-120C800-120 890 40 742 140C620 70 420 80 284 176Z" />
      <path d="M548-120Q548-156 574-166M330 40C380-10 440-36 510-42" fill="none" />
      <path d="M358 652Q512 780 680 652L708 716Q512 860 330 716Z" />
      <path d="M470 796L420 930L486 900L520 950L556 806Z" />
      <path d="M452 780Q510 750 572 782Q576 822 512 826Q450 822 452 780Z" />
    </>
  ),
  sombrero: (
    <>
      <path d="M322 110C322-70 390-170 512-124C634-170 702-70 702 110Z" />
      <path d="M322 40Q512-10 702 40" fill="none" />
      <path d="M110 96C300 130 724 130 914 96C880 200 690 196 512 190C334 196 144 200 110 96Z" />
    </>
  ),
  gorra: (
    <>
      <path d="M286 150C272-50 400-110 512-110C640-110 752-50 740 150Z" />
      <path d="M512-110V96M400-88C362-30 350 40 352 110M624-88C662-30 674 40 672 110" fill="none" />
      <path d="M284 150Q512 50 742 150Q780 232 704 224Q512 158 320 224Q246 232 284 150Z" />
      <ellipse cx="512" cy="-112" rx="24" ry="11" />
    </>
  ),
  corona: (
    <>
      <path d="M300 136L262-90L400 4L512-150L624 4L762-90L726 136Q512 84 300 136Z" />
      <path d="M292 82Q512 30 734 82" fill="none" />
      <circle cx="262" cy="-104" r="16" />
      <circle cx="512" cy="-166" r="16" />
      <circle cx="762" cy="-104" r="16" />
      <path d="M512-50L540-14L512 22L484-14Z" />
    </>
  ),
  lentes: (
    <g fill="none" strokeWidth="9">
      <rect x="350" y="282" width="152" height="122" rx="48" />
      <rect x="524" y="282" width="152" height="122" rx="48" />
      <path d="M502 326Q513 314 524 326M350 324L306 338M676 324L726 338" />
    </g>
  ),
  mono: (
    <>
      {SHIRT_COLLAR}
      <path d="M518 806L390 742Q372 806 390 874Z" />
      <path d="M518 806L646 742Q664 806 646 874Z" />
      <rect x="490" y="778" width="56" height="58" rx="14" />
    </>
  ),
  flor: (
    <g transform="translate(676 146)">
      {[0, 72, 144, 216, 288].map((turn) => (
        <ellipse key={turn} cx="0" cy="-46" rx="33" ry="40" transform={`rotate(${turn})`} />
      ))}
      <circle r="22" />
    </g>
  ),
  aretes: (
    <g fill="none" strokeWidth="6">
      <circle cx="334" cy="498" r="22" />
      <circle cx="702" cy="488" r="22" />
    </g>
  ),
  diadema: (
    <>
      <path d="M278 226C300 10 726 10 750 226L716 236C684 74 344 74 312 236Z" />
      <path d="M640 72L566 34V122ZM640 72L714 50V136Z" />
      <circle cx="640" cy="76" r="15" />
    </>
  ),
}

interface StyleExampleProps {
  styleId: DrawingStyleId
  traits: TraitSelection
}

/** Ejemplo de lo elegido, sin consultar a la IA: muestra más accesorios. */
export function StyleExample({ styleId, traits }: StyleExampleProps) {
  const style = DRAWING_STYLES.find((item) => item.id === styleId) ?? DRAWING_STYLES[0]
  return (
    <svg
      viewBox="-112 -237 1249 1249"
      className="booth-style-photo booth-style-photo--example"
      role="img"
      aria-label={`Ejemplo de ${style.label}`}
    >
      <image href={style.sample} width="1024" height="1024" />
      <g fill="#fff" stroke="#111" strokeWidth="4" strokeLinejoin="round" strokeLinecap="round">
        {traits.profession && LAYERS[traits.profession]}
        {traits.accessory && LAYERS[traits.accessory]}
      </g>
    </svg>
  )
}
