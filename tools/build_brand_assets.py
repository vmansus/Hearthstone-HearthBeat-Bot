"""Rebuild original HearthBeat SVG/PNG/Windows icon from vector geometry."""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
FLAME = [(128,34), (128,34,121,72,96,91), (96,91,102,72,100,63),
         (100,63,62,99,62,137), (62,137,62,179,92,204),
         (92,204,114,222,146,216), (146,216,190,209,194,167),
         (194,167,200,135,174,109), (174,109,174,135,163,142),
         (163,142,170,98,128,34)]


def outline():
    points = [FLAME[0]]
    current = FLAME[0]
    for x1,y1,x2,y2,x3,y3 in FLAME[1:]:
        x0,y0=current
        for n in range(1,25):
            t=n/24;u=1-t
            points.append((u*u*u*x0+3*u*u*t*x1+3*u*t*t*x2+t*t*t*x3,
                           u*u*u*y0+3*u*u*t*y1+3*u*t*t*y2+t*t*t*y3))
        current=(x3,y3)
    return points


def main():
    directory=ROOT/'assets';directory.mkdir(exist_ok=True)
    path='M128 34 '+ ' '.join('C'+' '.join(str(x) for x in segment) for segment in FLAME[1:])+' Z'
    svg=f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><title>HearthBeat Bot</title><rect x="4" y="4" width="248" height="248" rx="54" fill="#17212f"/><path d="{path}" fill="#f1a664"/><path d="M48 147H96L112 121L131 175L150 143H208" fill="none" stroke="#17212f" stroke-width="15" stroke-linecap="round" stroke-linejoin="round"/></svg>'''
    (directory/'hearthbeat.svg').write_text(svg,encoding='utf8')
    scale=4
    image=Image.new('RGBA',(256*scale,256*scale))
    draw=ImageDraw.Draw(image)
    draw.rounded_rectangle((16,16,1008,1008),radius=216,fill='#17212f')
    draw.polygon([(round(x*scale),round(y*scale)) for x,y in outline()],fill='#f1a664')
    pulse=[(48,147),(96,147),(112,121),(131,175),(150,143),(208,143)]
    draw.line([(x*scale,y*scale) for x,y in pulse],fill='#17212f',width=15*scale,joint='curve')
    for x,y in pulse:
        radius=7.5*scale
        draw.ellipse((x*scale-radius,y*scale-radius,x*scale+radius,y*scale+radius),fill='#17212f')
    image=image.resize((256,256),Image.Resampling.LANCZOS)
    image.save(directory/'hearthbeat.png')
    image.save(directory/'hearthbeat.ico',sizes=[(16,16),(20,20),(24,24),(32,32),(40,40),(48,48),(64,64),(128,128),(256,256)])
    print('Rebuilt HearthBeat SVG, PNG and multiresolution ICO.')


if __name__=='__main__':main()
