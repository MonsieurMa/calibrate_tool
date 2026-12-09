export interface PrincipleSection {
  heading: string;
  formula?: string;
  body: string;
}

export const PRINCIPLES: Record<string, { title: string; intro: string; sections: PrincipleSection[] }> = {
  mono: {
    title: "相机成像模型与张氏标定",
    intro: "相机把三维世界投影到二维像素。张氏标定用多幅不同姿态的平面标定板，把“内参（镜头）”和“每个视图的外参（板位姿）”一起解出来。",
    sections: [
      {
        heading: "坐标系：世界 / 标定板 → 相机 → 图像 → 像素",
        formula: "\\mathbf p \\sim \\pi\\big(K,\\,d,\\,[R\\mid t]\\,\\mathbf P_{board}\\big)",
        body: "本方法涉及五个记号：**世界坐标系 O_w**（固定参考系，点记 P_w）、**标定板坐标系 O_b**（原点在第一内角点，板面 z=0，点记 P_b；张氏法每个视图把当前板面作为物方坐标系）、**相机坐标系 O_c**（OpenCV 约定：x 向右、y 向下、z 沿光轴向前，点记 P_c）、**图像坐标系 O-xy**（原点在主点、x/y 与相机 x/y 平行、连续物理平面，单位 mm，**不用下标**）、**像素坐标系 O-uv**（原点在左上、u 向右、v 向下，单位 px）。外参 [R|t] 描述**世界 → 相机**：P_c = R P_w + t；若以当前板为物方，则写成 P_c = R P_b + t_b。内参 K 描述**相机 → 图像/像素**：s[u,v,1]^T = K P_c，畸变 d 在归一化图像坐标上修正。注意：相机 Z 轴（光轴）与图像平面的交点是**主点 (cx, cy)**，不是像素坐标系左上角 (0,0)；因此 Z 轴不穿过像素坐标系原点。3D 中橙色箭头标外参 [R|t]，紫色箭头标内参 K，并用虚线标出主点相对像素原点的偏移。",
      },
      {
        heading: "针孔投影",
        formula: "s\\begin{bmatrix}u\\\\v\\\\1\\end{bmatrix}=K[R\\mid t]\\begin{bmatrix}X\\\\Y\\\\Z\\\\1\\end{bmatrix}",
        body: "K 是内参矩阵（fx、fy、cx、cy），[R|t] 是标定板相对相机的姿态。真实镜头还有畸变 d，像素坐标要再经过一次非线性修正。",
      },
      {
        heading: "单应藏着内参",
        formula: "H=K[\\mathbf r_1\\ \\mathbf r_2\\ \\mathbf t]",
        body: "平面板的单应 H 可由四角点直接求出；它的前两列分别是 K·r1、K·r2，而 r1、r2 正交且等长，这给出关于 K⁻ᵀK⁻¹ 的线性约束——这就是张氏法的闭式解。",
      },
      {
        heading: "非线性精修",
        formula: "\\min_{K,d,\\{R_i,t_i\\}}\\sum_{i,j}\\left\\|\\pi(K,d,R_i,t_i,\\mathbf P_{ij})-\\mathbf p_{ij}\\right\\|^2",
        body: "以闭式内参为起点，Levenberg–Marquardt 同时优化 K、d 与每个视图的位姿，最小化重投影误差（像素）。RMS 偏大通常是角点检测受反光/遮挡影响，或板的倾斜不够多样。",
      },
      {
        heading: "为什么板要倾斜",
        body: "所有视图都正对相机时，焦距与距离在数学上无法分离；要让板绕两个轴各倾斜 20–40°，并覆盖画面各个区域。",
      },
    ],
  },
  nine_point: {
    title: "九点标定：平面单应",
    intro: "九点标定求一个 3×3 单应 H，把图像像素直接映射到平台（机械）坐标。它假定目标落在同一个平面上——这正是平面平台、传送带或龙门场景。",
    sections: [
      {
        heading: "坐标系：像素 → 平台",
        formula: "s\\begin{bmatrix}X\\\\Y\\\\1\\end{bmatrix}=H\\begin{bmatrix}u\\\\v\\\\1\\end{bmatrix}",
        body: "**像素坐标系 O-uv**：原点左上、u 向右、v 向下（px）。**平台坐标系**：由操作员测得的 9 个点定义，原点与轴向取决于你的机械/平台约定（mm）。H 直接把像素映射到平台，不经过相机坐标系 O_c——所以九点标定不需要外参；启用内参时，链路变为“去畸变 → H”，结果会记录 K 与“已去畸变”标志。3D 里竖立的是像平面 (u,v)，平台平面 (X,Y) 上是 9 个对应点与单应扭曲网格。",
      },
      {
        heading: "单应有 8 个自由度",
        formula: "s\\begin{bmatrix}X\\\\Y\\\\1\\end{bmatrix}=H\\begin{bmatrix}u\\\\v\\\\1\\end{bmatrix}",
        body: "H 有 8 个独立未知数，每个对应点给出两个线性方程，所以 4 个点即可确定 H；取 9 个点是为了覆盖整个工作区域并暴露测量误差。",
      },
      {
        heading: "畸变会破坏单应",
        formula: "(u',v')=\\mathrm{undistort}(u,v;K,d)",
        body: "单应严格成立的前提是无畸变针孔相机。镜头畸变大时（画面边缘几个像素），可先引用张氏标定的内参把像素去畸变，再套用 H；结果文件会记录“已去畸变”，下游必须走同一条链。",
      },
      {
        heading: "平台坐标从哪来",
        body: "图像点由标定板自动识别；9 个平台坐标需要操作员用机械示教或量具测得（mm），顺序与预览图编号 1–9 一致。",
      },
    ],
  },
  stereo: {
    title: "双目几何",
    intro: "两个固定相对位置的相机同时看同一个目标，就能像人眼一样得到深度。双目标定求出左右内参、两者之间的旋转 R 与平移 T（基线）。",
    sections: [
      {
        heading: "坐标系：左相机 → 右相机 → 校正",
        formula: "\\mathbf P_R = R\\,\\mathbf P_L + T",
        body: "**左/右相机坐标系 O_cL/O_cR**都是 OpenCV 相机系（x 右、y 下、z 前）。R、T 把左相机下的点变到右相机下；按这个约定，T 是**左相机原点在右相机系中的位置**（右相机在左相机 +x 方向 60 mm 时 T≈(−60, 0, 0)）。R1/R2 与 P1/P2 把两幅图旋转到**校正坐标系**（行对齐），Q 在**校正后的左相机系**给出三维点。3D 里两个视锥各带坐标轴，分别代表左、右相机。",
      },
      {
        heading: "极线约束",
        formula: "\\mathbf x_R^\\top E\\,\\mathbf x_L=0,\\quad E=[\\mathbf T]_\\times R",
        body: "左图一点在右图中只能落在一条直线上（极线），这条线由本质矩阵 E 给出；F = K_R⁻ᵀEK_L⁻¹ 把它搬到像素坐标。角点到极线的距离是双目标定质量的直接指标。",
      },
      {
        heading: "校正与视差",
        formula: "Z=\\frac{f_x\\,b}{d}",
        body: "校正（stereoRectify）把两幅图旋转到同一像平面并行对齐，匹配点只在一行内搜索；视差 d 越小点越远，b 是基线长度。Q 矩阵把 (u, v, d) 一次变成三维坐标。",
      },
      {
        heading: "内参从哪来",
        body: "可让双目标定自己分别解左右内参，也可以引用张氏结果：固定内参只解外参更稳定，作为初值则允许继续微调。",
      },
    ],
  },
  hand_eye: {
    title: "手眼标定 AX = XB",
    intro: "相机看到的是“标定板相对相机”的位姿，机器人知道的是“法兰相对基座”的位姿；手眼标定求出相机与法兰（眼在手）或相机与基座（眼在外）之间的固定变换 X。",
    sections: [
      {
        heading: "坐标系：基座 → 法兰 → 相机 → 标定板",
        formula: "C_b = F\\,X\\ (\\text{眼在手}),\\qquad C_b = X\\ (\\text{眼在外})",
        body: "**基座坐标系 O_base**（3D 原点处的大坐标轴）、**法兰坐标系 O_flange**（机器人位姿，可 flange_to_base 或 base_to_flange 输入）、**相机坐标系 O_c**、**标定板坐标系 O_b**。眼在手：F 是法兰→基座，X 是相机→法兰，相机在基座下 C=F·X，标定板在相机下由 PnP 得到；眼在外：X 就是相机→基座，板固定在法兰上（固定偏移 M），O_b=F·M，P=X⁻¹·O_b。3D 里每个位姿画一个法兰坐标轴，相机视锥随 F·X（或 X）摆放，板贴在对应位姿上。",
      },
      {
        heading: "运动方程",
        formula: "A_iX=XB_i",
        body: "对两组位姿 i、j，法兰在自身坐标系下的运动 A = G_j⁻¹G_i，相机看到的板运动 B = C_jC_i⁻1；中间只隔一个 X。多组运动联立，先用旋转部分解出 R_X，再线性解出 t_X。",
      },
      {
        heading: "位姿从哪来",
        formula: "C_i=\\mathrm{PnP}(\\mathbf P,\\mathbf p_i;K,d)",
        body: "板的图像位姿 C_i 由 PnP 求得，因此必须有相机内参——引用张氏结果或手动输入。机器人位姿一行一个，顺序与图像一一对应。",
      },
      {
        heading: "眼在手 vs 眼在外",
        formula: "C_b=F\\,X\\quad\\text{或}\\quad C_b=X",
        body: "眼在手：相机随法兰运动，相机在基座下的位姿 = 法兰位姿 · X；眼在外：相机固定，X 本身就是相机在基座下的位姿。",
      },
    ],
  },
};
