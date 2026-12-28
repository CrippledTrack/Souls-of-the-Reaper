#pragma once
#include <vulkan/vulkan.h>
#include <memory>
#include <vector>

namespace d3::shadow::stock {
bool OpenWindow(bool game);
bool PollWindow();
void CloseWindow();
void ClientSize(int *width, int *height);
bool CreateSurface(VkInstance instance, VkSurfaceKHR *surface);
void RecordOverlays(VkExtent2D extent);

// Keep the existing renderer's dispatch interface without using private SDK headers.
class VulkanInstance {
 public:
  static std::unique_ptr<VulkanInstance> Create(bool, bool);
  ~VulkanInstance() { if (handle_) vkDestroyInstance(handle_, nullptr); }
  VkInstance instance() const { return handle_; }
  const auto &functions() const { return *this; }
  void EnumeratePhysicalDevices(std::vector<VkPhysicalDevice>& devices) const;
  static constexpr auto vkCreateDevice = ::vkCreateDevice;
  static constexpr auto vkDestroyDevice = ::vkDestroyDevice;
  static constexpr auto vkDestroySurfaceKHR = ::vkDestroySurfaceKHR;
  static constexpr auto vkEnumerateDeviceExtensionProperties = ::vkEnumerateDeviceExtensionProperties;
  static constexpr auto vkGetDeviceProcAddr = ::vkGetDeviceProcAddr;
  static constexpr auto vkGetPhysicalDeviceFeatures2 = ::vkGetPhysicalDeviceFeatures2;
  static constexpr auto vkGetPhysicalDeviceMemoryProperties = ::vkGetPhysicalDeviceMemoryProperties;
  static constexpr auto vkGetPhysicalDeviceProperties = ::vkGetPhysicalDeviceProperties;
  static constexpr auto vkGetPhysicalDeviceQueueFamilyProperties = ::vkGetPhysicalDeviceQueueFamilyProperties;
  static constexpr auto vkGetPhysicalDeviceSurfaceCapabilitiesKHR = ::vkGetPhysicalDeviceSurfaceCapabilitiesKHR;
  static constexpr auto vkGetPhysicalDeviceSurfaceFormatsKHR = ::vkGetPhysicalDeviceSurfaceFormatsKHR;
  static constexpr auto vkGetPhysicalDeviceSurfaceSupportKHR = ::vkGetPhysicalDeviceSurfaceSupportKHR;
 private:
  VkInstance handle_ = VK_NULL_HANDLE;
};

struct DeviceFunctions {
  static constexpr auto vkAcquireNextImageKHR = ::vkAcquireNextImageKHR;
  static constexpr auto vkAllocateCommandBuffers = ::vkAllocateCommandBuffers;
  static constexpr auto vkAllocateDescriptorSets = ::vkAllocateDescriptorSets;
  static constexpr auto vkAllocateMemory = ::vkAllocateMemory;
  static constexpr auto vkBeginCommandBuffer = ::vkBeginCommandBuffer;
  static constexpr auto vkBindBufferMemory = ::vkBindBufferMemory;
  static constexpr auto vkBindImageMemory = ::vkBindImageMemory;
  static constexpr auto vkCmdBeginRendering = ::vkCmdBeginRendering;
  static constexpr auto vkCmdBindDescriptorSets = ::vkCmdBindDescriptorSets;
  static constexpr auto vkCmdBindIndexBuffer = ::vkCmdBindIndexBuffer;
  static constexpr auto vkCmdBindPipeline = ::vkCmdBindPipeline;
  static constexpr auto vkCmdBindVertexBuffers = ::vkCmdBindVertexBuffers;
  static constexpr auto vkCmdBlitImage = ::vkCmdBlitImage;
  static constexpr auto vkCmdClearColorImage = ::vkCmdClearColorImage;
  static constexpr auto vkCmdClearDepthStencilImage = ::vkCmdClearDepthStencilImage;
  static constexpr auto vkCmdCopyBufferToImage = ::vkCmdCopyBufferToImage;
  static constexpr auto vkCmdCopyImage = ::vkCmdCopyImage;
  static constexpr auto vkCmdCopyImageToBuffer = ::vkCmdCopyImageToBuffer;
  static constexpr auto vkCmdDraw = ::vkCmdDraw;
  static constexpr auto vkCmdDrawIndexed = ::vkCmdDrawIndexed;
  static constexpr auto vkCmdEndRendering = ::vkCmdEndRendering;
  static constexpr auto vkCmdPipelineBarrier = ::vkCmdPipelineBarrier;
  static constexpr auto vkCmdPushConstants = ::vkCmdPushConstants;
  static constexpr auto vkCmdResetQueryPool = ::vkCmdResetQueryPool;
  static constexpr auto vkCmdSetBlendConstants = ::vkCmdSetBlendConstants;
  static constexpr auto vkCmdSetCullMode = ::vkCmdSetCullMode;
  static constexpr auto vkCmdSetDepthCompareOp = ::vkCmdSetDepthCompareOp;
  static constexpr auto vkCmdSetDepthTestEnable = ::vkCmdSetDepthTestEnable;
  static constexpr auto vkCmdSetDepthWriteEnable = ::vkCmdSetDepthWriteEnable;
  static constexpr auto vkCmdSetFrontFace = ::vkCmdSetFrontFace;
  static constexpr auto vkCmdSetScissor = ::vkCmdSetScissor;
  static constexpr auto vkCmdSetViewport = ::vkCmdSetViewport;
  static constexpr auto vkCmdWriteTimestamp = ::vkCmdWriteTimestamp;
  static constexpr auto vkCreateBuffer = ::vkCreateBuffer;
  static constexpr auto vkCreateCommandPool = ::vkCreateCommandPool;
  static constexpr auto vkCreateDescriptorPool = ::vkCreateDescriptorPool;
  static constexpr auto vkCreateDescriptorSetLayout = ::vkCreateDescriptorSetLayout;
  static constexpr auto vkCreateFence = ::vkCreateFence;
  static constexpr auto vkCreateGraphicsPipelines = ::vkCreateGraphicsPipelines;
  static constexpr auto vkCreateImage = ::vkCreateImage;
  static constexpr auto vkCreateImageView = ::vkCreateImageView;
  static constexpr auto vkCreatePipelineLayout = ::vkCreatePipelineLayout;
  static constexpr auto vkCreateQueryPool = ::vkCreateQueryPool;
  static constexpr auto vkCreateSampler = ::vkCreateSampler;
  static constexpr auto vkCreateSemaphore = ::vkCreateSemaphore;
  static constexpr auto vkCreateShaderModule = ::vkCreateShaderModule;
  static constexpr auto vkCreateSwapchainKHR = ::vkCreateSwapchainKHR;
  static constexpr auto vkDestroyBuffer = ::vkDestroyBuffer;
  static constexpr auto vkDestroyCommandPool = ::vkDestroyCommandPool;
  static constexpr auto vkDestroyDescriptorPool = ::vkDestroyDescriptorPool;
  static constexpr auto vkDestroyDescriptorSetLayout = ::vkDestroyDescriptorSetLayout;
  static constexpr auto vkDestroyFence = ::vkDestroyFence;
  static constexpr auto vkDestroyImage = ::vkDestroyImage;
  static constexpr auto vkDestroyImageView = ::vkDestroyImageView;
  static constexpr auto vkDestroyPipeline = ::vkDestroyPipeline;
  static constexpr auto vkDestroyPipelineLayout = ::vkDestroyPipelineLayout;
  static constexpr auto vkDestroyQueryPool = ::vkDestroyQueryPool;
  static constexpr auto vkDestroySampler = ::vkDestroySampler;
  static constexpr auto vkDestroySemaphore = ::vkDestroySemaphore;
  static constexpr auto vkDestroyShaderModule = ::vkDestroyShaderModule;
  static constexpr auto vkDestroySwapchainKHR = ::vkDestroySwapchainKHR;
  static constexpr auto vkDeviceWaitIdle = ::vkDeviceWaitIdle;
  static constexpr auto vkEndCommandBuffer = ::vkEndCommandBuffer;
  static constexpr auto vkFreeDescriptorSets = ::vkFreeDescriptorSets;
  static constexpr auto vkFreeMemory = ::vkFreeMemory;
  static constexpr auto vkGetBufferDeviceAddress = ::vkGetBufferDeviceAddress;
  static constexpr auto vkGetBufferMemoryRequirements = ::vkGetBufferMemoryRequirements;
  static constexpr auto vkGetDeviceQueue = ::vkGetDeviceQueue;
  static constexpr auto vkGetImageMemoryRequirements = ::vkGetImageMemoryRequirements;
  static constexpr auto vkGetQueryPoolResults = ::vkGetQueryPoolResults;
  static constexpr auto vkGetSwapchainImagesKHR = ::vkGetSwapchainImagesKHR;
  static constexpr auto vkMapMemory = ::vkMapMemory;
  static constexpr auto vkQueuePresentKHR = ::vkQueuePresentKHR;
  static constexpr auto vkQueueSubmit = ::vkQueueSubmit;
  static constexpr auto vkQueueWaitIdle = ::vkQueueWaitIdle;
  static constexpr auto vkResetCommandBuffer = ::vkResetCommandBuffer;
  static constexpr auto vkResetFences = ::vkResetFences;
  static constexpr auto vkUpdateDescriptorSets = ::vkUpdateDescriptorSets;
  static constexpr auto vkWaitForFences = ::vkWaitForFences;
};
}  // namespace d3::shadow::stock
