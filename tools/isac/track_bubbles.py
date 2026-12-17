"""Compact target readouts positioned in display coordinates for any axis scale."""
from matplotlib.transforms import Bbox

class Readouts:
    def __init__(self,axis):
        self.axis=axis
        self.tags=[]
        for color in ('#ff799f','#65ecff'):
            tag=axis.annotate('',(0,0),xytext=(10,9),textcoords='offset points',
                              ha='left',va='bottom',linespacing=1.22,fontsize=9,
                              fontfamily='DejaVu Sans',color='#ffffff',
                              bbox=dict(boxstyle='round,pad=.38',fc='#0b2035',ec=color,
                                        lw=1.2,alpha=.96),animated=True,
                              annotation_clip=True,visible=False)
            self.tags.append(tag)
        self.items={}

    def clear(self):
        self.items={}
        for tag in self.tags:
            tag.set_visible(False)

    def update(self,estimates):
        self.clear()
        for i,p in estimates.items():
            tag=self.tags[i]
            tag.xy=p.distance,p.speed
            tag.set_text(f"{'AB'[i]}   {p.distance:.2f} m\n     {p.speed:+.2f} m/s")
            self.items[i]=tag.xy

    def draw(self):
        if not self.items:return
        ax=self.axis
        scale=ax.figure.dpi/72
        bounds=ax.bbox
        points={i:ax.transData.transform(xy) for i,xy in self.items.items()}
        used=[]
        for i,center in sorted(points.items()):
            tag=self.tags[i]
            tag.set_visible(bounds.contains(*center))
            if not tag.get_visible():continue
            cx,cy=center
            # Include patch padding and the width of the signed speed.
            width=(84 if abs(tag.xy[1])>=10 else 76)*scale
            height=34*scale
            options=[]
            for xdir,ydir in ((1,1),(1,-1),(-1,1),(-1,-1)):
                for gap in (10,56):
                    dx,dy=xdir*11,ydir*gap
                    x=cx+dx*scale-(width if xdir<0 else 0)
                    y=cy+dy*scale-(height if ydir<0 else 0)
                    box=Bbox.from_bounds(x-4*scale,y-4*scale,width+8*scale,height+8*scale)
                    outside=not (bounds.contains(*box.p0) and bounds.contains(*box.p1))
                    collision=any(box.overlaps(b) for b in used)
                    cover=any(box.padded(8*scale).contains(*pos) for j,pos in points.items() if i!=j)
                    score=100*outside+60*collision+30*cover+10*(gap>10)+2*(xdir<0)+(ydir<0)
                    options.append((score,dx,dy,box))
            _,dx,dy,box=min(options,key=lambda x:x[0])
            tag.set_position((dx,dy))
            tag.set_ha('left' if dx>0 else 'right')
            tag.set_va('bottom' if dy>0 else 'top')
            used.append(box)
            ax.draw_artist(tag)
