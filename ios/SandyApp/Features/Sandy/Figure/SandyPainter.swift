import MetalKit
import UIKit

/// Draws a frame of her with the shader in SandyShader.metal: into a view that moves, or once into a
/// picture for the places where she stays still.
@MainActor
final class SandyPainter {
    /// Nil only where there is no graphics chip to draw with.
    static let shared = SandyPainter()

    static let format = MTLPixelFormat.bgra8Unorm

    let device: MTLDevice
    private let queue: MTLCommandQueue
    private let pipeline: MTLRenderPipelineState
    private let stills = NSCache<NSString, UIImage>()

    private init?() {
        let pipeline = MTLRenderPipelineDescriptor()
        guard let device = MTLCreateSystemDefaultDevice(), let queue = device.makeCommandQueue(),
              let library = device.makeDefaultLibrary() else { return nil }
        pipeline.vertexFunction = library.makeFunction(name: "sandyVertex")
        pipeline.fragmentFunction = library.makeFunction(name: "sandyFragment")
        pipeline.colorAttachments[0].pixelFormat = Self.format
        guard let state = try? device.makeRenderPipelineState(descriptor: pipeline) else { return nil }
        self.device = device
        self.queue = queue
        self.pipeline = state
    }

    /// Draws into a view that moves. `done` gets the seconds the graphics chip took.
    func draw(_ picture: SandyPicture, in view: MTKView, done: @escaping @Sendable (Double) -> Void) {
        guard let pass = view.currentRenderPassDescriptor, let drawable = view.currentDrawable,
              let buffer = queue.makeCommandBuffer() else { return }
        encode(picture, pass, buffer)
        buffer.present(drawable)
        buffer.addCompletedHandler { done($0.gpuEndTime - $0.gpuStartTime) }
        buffer.commit()
    }

    /// The picture that shows a mood best, `pixels` high; drawn the first time it is asked for.
    func still(_ mood: String, _ part: SandyPicture.Part, ground: SandyPicture.Ground, pixels: Int) -> UIImage? {
        let key = "\(mood) \(part) \(ground) \(pixels)" as NSString
        if let known = stills.object(forKey: key) { return known }
        let picture = SandyPicture(.still(mood), part: part, pixels: pixels, ground: ground, poses: .shared)
        guard let image = image(picture, pixels) else { return nil }
        stills.setObject(image, forKey: key)
        return image
    }

    private func encode(_ picture: SandyPicture, _ pass: MTLRenderPassDescriptor, _ buffer: MTLCommandBuffer) {
        guard let encoder = buffer.makeRenderCommandEncoder(descriptor: pass) else { return }
        let row = MemoryLayout<SIMD4<Float>>.stride
        encoder.setRenderPipelineState(pipeline)
        encoder.setFragmentBytes(picture.rows, length: picture.rows.count * row, index: 0)
        encoder.setFragmentBytes(picture.said, length: picture.said.count * MemoryLayout<Float>.stride, index: 1)
        encoder.setFragmentBytes(picture.line, length: picture.line.count * row, index: 2)
        encoder.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
        encoder.endEncoding()
    }

    private func image(_ picture: SandyPicture, _ pixels: Int) -> UIImage? {
        let shape = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: Self.format, width: pixels, height: pixels,
                                                             mipmapped: false)
        shape.usage = .renderTarget
        shape.storageMode = .private
        let row = pixels * 4, pass = MTLRenderPassDescriptor()
        guard let texture = device.makeTexture(descriptor: shape),
              let bytes = device.makeBuffer(length: row * pixels, options: .storageModeShared),
              let buffer = queue.makeCommandBuffer() else { return nil }
        pass.colorAttachments[0].texture = texture
        pass.colorAttachments[0].loadAction = .dontCare
        pass.colorAttachments[0].storeAction = .store
        encode(picture, pass, buffer)
        guard let copy = buffer.makeBlitCommandEncoder() else { return nil }
        copy.copy(from: texture, sourceSlice: 0, sourceLevel: 0, sourceOrigin: MTLOrigin(),
                  sourceSize: MTLSize(width: pixels, height: pixels, depth: 1),
                  to: bytes, destinationOffset: 0, destinationBytesPerRow: row, destinationBytesPerImage: row * pixels)
        copy.endEncoding()
        buffer.commit()
        buffer.waitUntilCompleted()
        guard buffer.status == .completed else { return nil }
        return Self.image(Data(bytes: bytes.contents(), count: row * pixels), pixels)
    }

    private static func image(_ bytes: Data, _ pixels: Int) -> UIImage? {
        let order = CGBitmapInfo.byteOrder32Little.rawValue | CGImageAlphaInfo.premultipliedFirst.rawValue
        guard let provider = CGDataProvider(data: bytes as CFData),
              let colours = CGColorSpace(name: CGColorSpace.sRGB),
              let image = CGImage(width: pixels, height: pixels, bitsPerComponent: 8, bitsPerPixel: 32,
                                  bytesPerRow: pixels * 4, space: colours, bitmapInfo: CGBitmapInfo(rawValue: order),
                                  provider: provider, decode: nil, shouldInterpolate: true, intent: .defaultIntent)
        else { return nil }
        return UIImage(cgImage: image)
    }
}
