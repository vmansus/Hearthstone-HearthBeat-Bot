"""Check the cyan confirm button without OCR or foreground input."""
import numpy as np


def confirm_button_visible(pixels, geometry):
    x,y=geometry.client_point(960,850)
    scale=min(geometry.size[0]/1920,geometry.size[1]/1080)
    rx,ry=max(3,round(75*scale)),max(3,round(25*scale))
    roi=pixels[max(0,y-ry):y+ry+1,max(0,x-rx):x+rx+1,:3].astype(np.int16)
    if roi.size==0:return False
    b,g,r=roi[:,:,0],roi[:,:,1],roi[:,:,2]
    cyan=(b>170)&(g>145)&(r<210)&(b-r>25)
    return bool(cyan.mean()>.22 and (cyan.mean(axis=0)>.15).mean()>.65)


def end_turn_button_enabled(pixels,geometry):
    x,y=geometry.client_point(1550,500)
    scale=min(geometry.size[0]/1920,geometry.size[1]/1080)
    rx,ry=max(3,round(53*scale)),max(3,round(18*scale))
    roi=pixels[max(0,y-ry):y+ry+1,max(0,x-rx):x+rx+1,:3].astype(np.int16)
    if roi.size==0:return False
    b,g,r=roi[:,:,0],roi[:,:,1],roi[:,:,2]
    gold=(r>120)&(g>95)&(b<125)&(r-b>45)&(g-b>35)
    green=(g>105)&(g>r*1.05)&(g>b*1.25)
    # Keep the dark label test so bright board/intro effects are not buttons.
    label=np.max(roi,axis=2)<90
    return bool((gold|green).mean()>.32 and label.mean()>.06)
